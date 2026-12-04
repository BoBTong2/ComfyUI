"""Match the scale and floor line of the two body photographs on a studio sheet."""
import importlib.util
from pathlib import Path

import cv2
import numpy as np
import torch
from PIL import Image

import folder_paths


STANDING_POSE = (
    "For every body view use a natural upright standing studio portrait, regardless of the pose in the clothing reference. "
    "Spine tall with the ribcage stacked over the hips — never lean, hunch, bow or fold forward from the waist. "
    "Contrapposto: shift most weight onto one leg so the hip on that side sits slightly higher and the free knee "
    "softens a little. Shoulders stay relaxed and nearly level. Arms hang loosely with a finger-width gap from the "
    "torso; hands soft at the sides, not fists and not resting on the thighs. Feet about hip-width with toes angled "
    "a few degrees outward — never glued together, never planted wide like a mannequin or military attention, never "
    "a T-pose. No crouch, half-sitting, slumped torso, looking-down chin or leaning on furniture. "
)

# Face + front full-body panels: override closed eyes / looking away / slumped pose from the identity photo.
FRONT_FACING = (
    "In the face close-up and the front full-body view the head is upright and square to the camera, chin parallel "
    "to the floor, both eyes fully open with visible irises and pupils, looking straight into the lens. "
    "Do not copy closed eyes, downward gaze, upward glance from a tilted head, head tilt, seated pose, forward lean "
    "or slumped posture from the identity or clothing reference. "
)

NEUTRAL_EXPRESSION = (
    "Neutral calm resting expression with a relaxed mouth — not a wide smile, grimace, pout or dramatic fashion face. "
)

SHEET_BACKDROP = (
    "Pure white seamless studio backdrop and floor (#FFFFFF), even soft light, no grey sweep, no props, no lettering. "
)

# Shared identity/wardrobe lock for sheet body panels — no garment-category hardcoding.
WARDROBE_IDENTITY = (
    "Lock identity and wardrobe to the references. From the clothing/body reference: copy every visible "
    "garment category, cut, hem length, fit, fabric, color, how open or closed the top is, footwear "
    "silhouette, and every worn accessory (earrings, watch, jewelry, bags) exactly — do not invent a "
    "different lower garment, add tights/hosiery that are not in the clothing reference, invent a phone "
    "or handheld prop, or change hem length. From the face reference: match facial identity, open eyes "
    "looking into the lens, hair length and parting. Restage only pose and camera onto an upright "
    "standing studio portrait; keep wardrobe and identity locked while ignoring any looking-down, "
    "asleep, or seated pose in the clothing photo. "
)


def _chin(panel):
    width, height = panel.size
    scale = min(2., 1024 / max(width, height))
    rgb = np.asarray(panel.convert("RGB"))
    bgr = cv2.resize(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), None, fx=scale, fy=scale)
    model = Path(folder_paths.models_dir) / "detection/face_detection_yunet_2023mar.onnx"
    detector = cv2.FaceDetectorYN.create(str(model), "", bgr.shape[:2][::-1], .65)
    rows = detector.detect(bgr)[1]
    if rows is None:
        return None
    faces = [row[:4] / scale for row in rows if row[1] < bgr.shape[0] * .55]
    if not faces:
        return None
    x,y,fw,fh=min(faces,key=lambda box:abs(box[0]+box[2]/2-width/2))
    return min(height-1, max(0, round(y+1.12*fh)))


def neck_down(panel, cut=None):
    cut=_chin(panel) if cut is None else cut
    if not cut:return panel
    rgb=np.array(panel.convert("RGB"))
    margin=max(1,panel.width//24)
    left=np.median(rgb[:cut,:margin],axis=1,keepdims=True)
    right=np.median(rgb[:cut,-margin:],axis=1,keepdims=True)
    weight=np.linspace(0,1,panel.width)[None,:,None]
    rgb[:cut]=np.rint(left*(1-weight)+right*weight).astype(np.uint8)
    return Image.fromarray(rgb)


def body_landmarks(panels):
    from ultralytics import YOLO
    detector=YOLO(str(Path(folder_paths.models_dir)/"ultralytics/segm/person_yolov8m-seg.pt"))
    detections=detector.predict(panels,device="cpu",classes=[0],verbose=False)
    root=Path(__file__).resolve().parent/"custom_nodes/comfyui_controlnet_aux"
    helper=root/"src/custom_controlnet_aux/dwpose/dw_torchscript/jit_pose.py"
    spec=importlib.util.spec_from_file_location("sheet_framing_pose",helper)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    model=None
    marks=[]
    for panel,detection in zip(panels,detections):
        w,h=panel.size
        boxes=[b for b in detection.boxes.xyxy.cpu().numpy() if b[3]-b[1]>.38*h and .16*w<(b[0]+b[2])/2<.84*w]
        if not boxes:
            marks.append(None)
            continue
        box=max(boxes,key=lambda b:(b[3]-b[1])*(b[2]-b[0]))
        if model is None:
            model=torch.jit.load(str(root/"ckpts/hr16/DWPose-TorchScript-BatchSize5/dw-ll_ucoco_384_bs5.torchscript.pt"),map_location="cpu").float().eval()
        with torch.inference_mode():
            points,scores=module.inference_pose(model,box[None],np.asarray(panel.convert("RGB")))
        shoulders=points[0,5:7,1][scores[0,5:7].reshape(-1)>=.30]
        shoulder=float(np.mean(shoulders)) if len(shoulders) else None
        marks.append((box,shoulder))
    return marks


def match_body_views(front,back,hide_front_face):
    panels=[front,back]
    marks=body_landmarks(panels)
    if hide_front_face:
        cut=_chin(front)
        if cut is None and marks[0] is not None:
            box,shoulder=marks[0]
            # A neck-down photograph may already start at the collar.
            if shoulder is not None and shoulder-box[1]>.09*(box[3]-box[1]):
                cut=round(shoulder-.035*(box[3]-box[1]))
        if cut:panels[0]=neck_down(front,max(0,min(front.height-1,cut)))
    if any(mark is None for mark in marks):return panels
    # Use equivalent anatomical landmarks even if the front head was cropped.
    if any(shoulder is None for _,shoulder in marks):
        if hide_front_face:return panels
        marks=[(box,box[1]) for box,_ in marks]
    spans=[float(box[3]-shoulder) for box,shoulder in marks]
    if min(spans)<.30*min(p.height for p in panels):return panels
    span=min(spans)
    floor=min(min(p.height for p in panels)*.98,max(box[3] for box,_ in marks))
    for i,(panel,(box,_),original_span) in enumerate(zip(panels,marks,spans)):
        scale=span/original_span
        cx=(box[0]+box[2])/2
        if scale>.997 and abs(floor-box[3])<1:continue
        transform=np.float32([[scale,0,(1-scale)*cx],[0,scale,floor-scale*box[3]]])
        rgb=np.asarray(panel)
        pixels=cv2.warpAffine(rgb,transform,panel.size,flags=cv2.INTER_LANCZOS4,borderMode=cv2.BORDER_REPLICATE)
        # When a head or shoe touches the source edge, extend only studio wall or floor.
        # Repeating that row would stretch hair or shoes into the new margin.
        for row,margin in ((0,slice(0,max(0,round(transform[1,2])))),
                           (-1,slice(max(0,round(scale*panel.height+transform[1,2])),panel.height))):
            if margin.stop<=margin.start:continue
            side=max(1,panel.width//20)
            line=np.linspace(np.median(rgb[row,:side],axis=0),np.median(rgb[row,-side:],axis=0),panel.width)
            pixels[margin]=np.rint(line).astype(np.uint8)
        panels[i]=Image.fromarray(pixels)
    return panels


def frame_pil_sheet(image,hide_front_face):
    w,h=image.size
    left,middle=w//3,2*w//3
    front,back=match_body_views(image.crop((left,0,middle,h)),image.crop((middle,0,w,h)),hide_front_face)
    result=image.copy()
    result.paste(front,(left,0))
    result.paste(back,(middle,0))
    return result


def frame_sheet(images,hide_front_face):
    result=images.clone()
    left=images.shape[2]//3
    for i,image in enumerate(images):
        source=Image.fromarray(image[:,:,:3].detach().cpu().clamp(0,1).mul(255).round().byte().numpy())
        framed=frame_pil_sheet(source,hide_front_face)
        result[i,:,left:,:3]=torch.from_numpy(np.array(framed)[:,left:]).to(image)/255
    return result
