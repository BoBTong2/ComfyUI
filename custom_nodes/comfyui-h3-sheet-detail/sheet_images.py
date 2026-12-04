"""Extract identity references and compose continuation character sheets."""
from pathlib import Path

import numpy as np
import torch
from PIL import Image, ImageDraw, ImageFilter, ImageOps
import folder_paths
from character_sheet_framing import (
    FRONT_FACING, NEUTRAL_EXPRESSION, SHEET_BACKDROP, STANDING_POSE, WARDROBE_IDENTITY,
)
from .panel_layout import center_body

SINGLE = "한 장으로 생성"
SPLIT = "세 시점 따로 생성"


class SheetMethod:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required":{"method":([SINGLE,SPLIT],{"default":SINGLE,"display_name":"시트 생성 방식"})}}
    RETURN_TYPES=("STRING",)
    FUNCTION="select"
    CATEGORY="H3/Continuation"

    def select(self,method):
        return (method,)


def tensor(image):
    return torch.from_numpy(np.array(image.convert("RGB"), dtype=np.float32)/255).unsqueeze(0)


def waist_visible(points, scores, mask):
    """Look for visible lower torso inside this person's segmentation mask."""
    h,w = mask.shape
    shoulders = points[[5,6]]
    waist = []
    for shoulder,hip in ((5,11),(6,12)):
        if min(scores[shoulder],scores[hip]) >= .30:
            torso = points[hip]-points[shoulder]
            if np.linalg.norm(torso) >= 8:
                waist.append(points[shoulder]+.74*torso)
    if waist:
        center = np.mean(waist,axis=0)
        probes = [center,*[(center+p)*.5 for p in waist]]
    else:
        # A waist-up crop can cut off both hip landmarks. Use shoulder width
        # only when both shoulders are distinct and the face establishes direction.
        if min(scores[0],scores[5],scores[6]) < .30:
            return False
        mid = shoulders.mean(axis=0)
        dx,dy = shoulders[1]-shoulders[0]
        axis = np.array([-dy,dx])
        toward_body = mid-points[0]
        span = np.linalg.norm(axis)
        if span < max(8,.8*np.linalg.norm(toward_body)) or abs(axis@toward_body) < .5*span*np.linalg.norm(toward_body):
            return False
        probes = [mid+axis*np.sign(axis@toward_body)]
    for probe in probes:
        x,y = np.rint(probe).astype(int)
        if 1 <= x < w-1 and 1 <= y < h-1 and mask[y-1:y+2,x-1:x+2].mean() > .65:
            return True
    return False


def extract_subject(frame, number):
    import cv2
    from zipfile import ZipFile
    from . import detect_meshes, select_face
    from .person_selector import target_face
    face_task = Path(folder_paths.models_dir)/"detection/mediapipe/face_landmarker.task"
    with ZipFile(face_task) as bundle:
        detector,mesh=[cv2.dnn.readNetFromTFLite(np.frombuffer(bundle.read(n),np.uint8))
                       for n in ("face_detector.tflite","face_landmarks_detector.tflite")]
    for k in reversed(range(frame.shape[0])):
        rgb = np.ascontiguousarray(frame[k,:,:,:3].detach().cpu().clamp(0,1).mul(255).round().numpy(),dtype=np.uint8)
        if number < 0:
            try:
                pts,box=target_face(rgb,mesh,number)
                break
            except ValueError:
                if k==0:raise
                continue
        faces = detect_meshes(rgb,detector,mesh)
        if faces:
            pts=select_face(faces,number,False,rgb.shape[1])
            break
    else:
        raise ValueError("복원한 끝 프레임에서 얼굴을 찾지 못했습니다. 캐릭터 시트를 직접 선택하거나 ‘캐릭터 시트 없이 생성’을 켜세요.")
    image = Image.fromarray(rgb)
    w,h = image.size
    x0,y0=pts.min(axis=0)
    x1,y1=pts.max(axis=0)
    cx,cy=(x0+x1)/2,(y0+y1)/2
    side=max(x1-x0,y1-y0)*1.55
    if number < 0:
        x,y,bw,bh=box
        cx,cy=x+bw/2,y+bh/2
        side=max(bw,bh)*1.05
    face=image.crop((max(0,int(cx-side/2)),max(0,int(cy-.55*side)),min(w,int(cx+side/2)),min(h,int(cy+.45*side))))
    face=ImageOps.fit(face,(512,512),method=Image.Resampling.LANCZOS)
    mask=clothing_mask(rgb,cx,cy,side)
    if mask is not None:
        isolated=Image.composite(image,Image.new("RGB",image.size,(255,255,255)),mask)
        return face,isolated.crop(mask.getbbox())
    return face,None


def person_segments(rgb):
    from ultralytics import YOLO
    seg_file=Path(folder_paths.models_dir)/"ultralytics/segm/person_yolov8m-seg.pt"
    if not seg_file.is_file():raise ValueError("설치된 인물 분할 모델을 찾을 수 없습니다.")
    result=YOLO(str(seg_file)).predict(Image.fromarray(rgb),device="cpu",verbose=False,retina_masks=True,classes=[0])[0]
    if result.masks is None:return []
    return list(zip(result.masks.data.cpu().numpy(),result.boxes.xyxy.cpu().numpy()))


def segment_at(segments,cx,cy):
    for mask,box in segments:
        h,w=mask.shape
        if mask[int(np.clip(cy,0,h-1)),int(np.clip(cx,0,w-1))]>.5:return mask,box
    return None


def waist_mask(rgb,segment,face_hint=None):
    import importlib.util
    mask,box=segment
    aux=Path(__file__).resolve().parents[1]/"comfyui_controlnet_aux"
    helper=aux/"src/custom_controlnet_aux/dwpose/dw_torchscript/jit_pose.py"
    spec=importlib.util.spec_from_file_location("h3_dwpose_inference",helper)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    pose=torch.jit.load(str(aux/"ckpts/hr16/DWPose-TorchScript-BatchSize5/dw-ll_ucoco_384_bs5.torchscript.pt"),map_location="cpu").float().eval()
    with torch.inference_mode():
        points,scores=module.inference_pose(pose,box[None],rgb)
    pts,score=points[0],scores[0].reshape(-1)
    if face_hint is not None:
        cx,cy,side=face_hint
        if np.linalg.norm(pts[0]-np.array([cx,cy]))>side*.65:return None
    if waist_visible(pts,score,mask):
        alpha=Image.fromarray(np.uint8(mask.clip(0,1)*255))
        if face_hint is None:
            shoulders=pts[[5,6]][score[[5,6]]>=.30]
            if not len(shoulders):return None
            cut=int(np.clip(shoulders[:,1].min(),0,alpha.height))
            alpha.paste(0,(0,0,alpha.width,cut))
        if alpha.getbbox():return alpha
    return None


def clothing_mask(rgb,cx,cy,side):
    segment=segment_at(person_segments(rgb),cx,cy)
    return waist_mask(rgb,segment,(cx,cy,side)) if segment is not None else None


class PortraitPlan:
    PROMPT = ("Create a new photorealistic studio identity portrait of the exact person in the reference. "
              "Straight-on eye-level headshot, both eyes fully open with visible irises and pupils looking "
              "straight into the lens, even soft light and a pure white seamless background. "
              + NEUTRAL_EXPRESSION +
              "Include the whole head, hairline, chin and a little of the shirt collar. "
              "Preserve facial proportions, eye shape and spacing, nose, lips, complexion, hairstyle, age, "
              "and every visible earring or facial accessory from the reference. "
              "Do not copy closed eyes, downward gaze or a tilted head from the source photo. "
              "Center the midpoint between the eyes and the bridge of the nose on the vertical centerline "
              "of this square portrait. Face straight forward with balanced space on both sides of the head. "
              "Show natural skin texture. One person, no text.")

    @classmethod
    def INPUT_TYPES(cls):
        return {"required":{"restored":("IMAGE",),"person":("INT",{"default":0,"min":-5,"max":8}),
                            "prompt":("STRING",{"multiline":True,"default":cls.PROMPT})},
                "optional":{"selection":("H3_SHEET_SELECTION",)}}
    RETURN_TYPES=("STORY_PLAN","H3_SHEET_SUBJECT")
    FUNCTION="prepare"
    CATEGORY="H3/Continuation"

    def prepare(self,restored,person,prompt,selection=None):
        if selection is None:
            face,body=extract_subject(restored,person)
        else:
            from .video_references import restored_references
            face,body=restored_references(restored,selection)
        return {"refs":[tensor(face)],"prompt":prompt,"dims":(768,768)},(face,body)


def three_view_layout():
    """Spatial reference only. Krea renders the complete photograph in one latent."""
    canvas=Image.new("RGB",(768,384),(255,255,255))
    draw=ImageDraw.Draw(canvas)
    draw.ellipse((43,40,213,255),fill=(210,210,210))
    draw.polygon([(95,241),(161,241),(166,275),(234,301),(249,330),(249,371),
                  (7,371),(7,330),(22,301),(90,275)],fill=(200,200,200))
    # Contrapposto placeholders: weight on one leg, free knee soft, arms near torso.
    for x, head, hip, free in ((384, 168, -10, 8), (640, 130, 8, -6)):
        draw.ellipse((x - 14, 34, x + 14, 74), fill=(head,) * 3)
        outline = [
            (x - 7, 70), (x + 7, 70), (x + 9, 78), (x + 18 + hip, 94), (x + 24 + hip, 186),
            (x + 20 + hip, 188), (x + 12, 128), (x + 14 + free // 2, 208),
            (x + 10 + free, 328), (x + 16 + free, 344), (x + 2 + free, 344),
            (x + hip // 2, 226), (x - 6 - free // 2, 344), (x - 18 - free // 2, 344),
            (x - 12, 328), (x - 16, 208), (x - 14, 128), (x - 20 + hip, 188),
            (x - 24 + hip, 186), (x - 18 + hip, 94), (x - 9, 78),
        ]
        draw.polygon(outline, fill=(195, 195, 195))
        if x == 384:
            for eye in (x - 5, x + 5):
                draw.ellipse((eye - 2, 49, eye + 2, 53), fill=(80,) * 3)
            draw.line([(x - 3, 63), (x + 3, 63)], fill=(100,) * 3, width=2)
    return canvas.filter(ImageFilter.GaussianBlur(3))


class BodyPlans:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required":{"subject":("H3_SHEET_SUBJECT",)},
                "optional":{"sheet_method":("STRING",{"forceInput":True})}}
    RETURN_TYPES=("STORY_PLAN","STORY_PLAN")
    RETURN_NAMES=("front","back")
    FUNCTION="prepare"
    CATEGORY="H3/Continuation"

    def prepare(self,subject,sheet_method=SPLIT):
        face,body=subject
        if body is None:raise ValueError("전신을 생성할 수 있는 인물 참조가 없습니다.")
        clothing=ImageOps.contain(body,(512,768),method=Image.Resampling.LANCZOS)
        if sheet_method==SINGLE:
            prompt=("Turn the three placeholders in the first reference into three studio photographs of the one person "
                    "in the second reference. Preserve the positions and scale of these three subjects across one canvas: "
                    "a large front-facing head-and-shoulders portrait with both eyes open looking straight at the camera; "
                    "in the center, a natural full-length frontal standing portrait looking straight at the camera with "
                    "clear contrapposto weight shift and relaxed arms — face drawn as part of this same full-body "
                    "exposure with continuous neck lighting (do not paste the left headshot onto the body); "
                    "on the right, a full-length photograph "
                    "from directly behind: nape, back of outfit and heels visible, head turned directly away. "
                    + STANDING_POSE + FRONT_FACING + SHEET_BACKDROP + WARDROBE_IDENTITY +
                    "Photograph both standing views head to toe at identical scale "
                    "and camera distance. Align both crowns, shoulders and soles. Center each view in its third with floor below the shoes. "
                    "Keep the same hairstyle, build, garment cut, hem length and colors in every view. "
                    "For clothing outside the source frame, choose one consistent design for front and back. "
                    "Use the portrait on the left of the second reference for face, hair and skin. "
                    "Use its clothing photograph on the right for wardrobe and build. "
                    "No other subjects, lettering, borders or props.")
            references=Image.new("RGB",(1024,768),(255,255,255))
            references.paste(ImageOps.fit(face,(512,512)),(0,128))
            references.paste(clothing,(512+(512-clothing.width)//2,(768-clothing.height)//2))
            return {"refs":[tensor(three_view_layout()),tensor(references)],"prompt":prompt,"dims":(1536,768),
                    "layout_reference":True,"edit_strength":0.90},None
        # Open-eye face as A (upright head/gaze). Clothing board as B (wardrobe). Empty latent —
        # no edit_strength — so sleeping subway pixels are not the noise start. WARDROBE_IDENTITY
        # + large clothing board keep skirt/heels/accessories without the 0.90 pose lock.
        wardrobe_board=Image.new("RGB",(512,768),(255,255,255))
        wardrobe_board.paste(clothing,((512-clothing.width)//2,(768-clothing.height)//2))
        face_board=tensor(ImageOps.pad(face,(512,768),method=Image.Resampling.LANCZOS,color=(255,255,255)))
        refs=[face_board,tensor(wardrobe_board)]
        plans=[]
        for direction, face_bits in (
            ("facing straight forward in a natural upright standing portrait from crown to soles",
             FRONT_FACING + NEUTRAL_EXPRESSION +
             "Head upright, chin level, both eyes open into the lens — never looking down. "
             "Torso upright over the hips with no forward lean. Empty hands at the sides — no phone. "
             "Draw the face as part of this same full-body photograph — continuous skin and light from jaw into neck. "),
            ("facing directly away with the back of the head square to the camera, face completely hidden",
             "True rear view: nose points straight away from the lens; do not twist into a look-over-shoulder pose "
             "or three-quarter profile. Keep the same loose hair length and parting as the front view — no new ponytail. "
             "Spine upright with the same natural contrapposto as the front view. Empty hands — no phone. "),
        ):
            prompt=(f"Create one new pure-white studio photograph of this person standing naturally upright, {direction}. "
                    + STANDING_POSE + face_bits + SHEET_BACKDROP + WARDROBE_IDENTITY +
                    "Reference one is the open-eye face. Reference two is the clothing/body photograph. "
                    "Restage pose and camera completely — do not copy a seated pose, downward chin, forward lean, "
                    "hand-on-thigh, phone, look-over-shoulder twist, ponytail, or closed eyes from either reference. "
                    "Center the torso on the vertical midline of this single panel. Leave equal clear space "
                    "beside each arm. Pull the camera back to show the entire crown and both shoes. Leave clearly "
                    "visible empty studio wall above the hair and floor below the feet.")
            plans.append({"refs":refs,"prompt":prompt,"dims":(512,768),"restage_person":True})
        return tuple(plans)


def compose_sheet(portrait,views):
    from ultralytics import YOLO
    w,h=views[0].size
    sheet=Image.new("RGB",(3*w,h),(255,255,255))
    sheet.paste(portrait.resize((w,w),Image.Resampling.LANCZOS),(0,(h-w)//2))
    detector=YOLO(str(Path(folder_paths.models_dir)/"ultralytics/segm/person_yolov8m-seg.pt"))
    results=detector.predict(views,device="cpu",verbose=False,classes=[0],retina_masks=True)
    for i,(view,result) in enumerate(zip(views,results)):
        if result.masks is not None and len(result.boxes)==1:
            view=center_body(view,result.masks.data[0].cpu().numpy())
        sheet.paste(view,((i+1)*w,0))
    return sheet,"얼굴_전신앞뒤"


def make_sheet(subject, portrait):
    face,body=subject
    if body is None:return portrait,"얼굴"
    import nodes
    from comfy_extras.nodes_qwen import TextEncodeQwenImage21
    from comfy_extras.nodes_custom_sampler import SamplerCustom
    import comfy.samplers
    model=nodes.NODE_CLASS_MAPPINGS["DirectImageDiffusionLoader"]().load_model("qwen-image-2.1-UC-BF16.gguf","default")[0]
    clip=nodes.CLIPLoader().load_clip("qwen3vl_8b_int8_convrot.safetensors","qwen_image")[0]
    vae=nodes.VAELoader().load_vae("qwen_image_2.1_vae_bf16.safetensors")[0]
    canvas=ImageOps.pad(body,(512,768),method=Image.Resampling.LANCZOS,color=(255,255,255))
    sigmas=torch.tensor([1.,.978453,.95418,.926626,.89508,.845148,.704534,.414568,0.])
    views=[]
    for i,view in enumerate(("straight-on wardrobe view from the base of the neck to the soles, head and chin outside the top edge","full-length rear view from crown to soles, back to camera, back of head visible")):
        prompt=(f"Create one photographic {view} of the same single person. Center the torso horizontally within this "
                f"single panel, with equal empty space on the left and right and room below both shoes. "
                f"{STANDING_POSE}{SHEET_BACKDROP}Preserve the exact visible clothing, hairstyle, build, colors and "
                f"identity in references one and two. Complete missing details consistently. No words, no collage.")
        pos,neg,latent=TextEncodeQwenImage21.execute(clip,prompt,"",vae,resolution=0,images={"image_1":tensor(canvas),"image_2":tensor(face)}).args
        samples=SamplerCustom.execute(model,True,42+i,1.,pos,neg,comfy.samplers.sampler_object("euler"),sigmas,latent).args[0]
        out=nodes.VAEDecode().decode(vae,samples)[0][0,...,:3].detach().cpu().clamp(0,1)
        views.append(Image.fromarray((out*255).round().byte().numpy()))
    return compose_sheet(portrait,views)


