import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

const NODE_TYPE = "H3DirectVideoConditioning";
const STORAGE_KEY = "comfyui.gemma_interview.saved_session.v1";

function gemmaVideoState() {
    const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || "null");
    const state = saved?.media_type === "video" ? saved : saved?.drafts_by_mode?.video;
    if (!state) throw new Error("이 브라우저에 저장된 Gemma 영상 인터뷰가 없습니다. 같은 ComfyUI 주소에서 영상 인터뷰를 먼저 사용해 주세요.");
    return state;
}

function setWidget(node, name, value) {
    const widget = node.widgets?.find(item => item.name === name);
    if (!widget) throw new Error(`필요한 설정을 찾지 못했습니다: ${name}`);
    if (Array.isArray(widget.options?.values) && !widget.options.values.includes(value)) widget.options.values.push(value);
    widget.value = value;
    widget.callback?.(value);
}

function report(node, message) {
    node.title = "H3 다이렉트 · " + message;
    node.graph?.change();
    node.setDirtyCanvas(true, true);
}

app.registerExtension({
    name: "local.H3DirectVideo.GemmaImport",
    async beforeRegisterNodeDef(nodeType, nodeData) {
        if (![NODE_TYPE, "H3DirectPOVConditioning"].includes(nodeData.name)) return;
        const original = nodeType.prototype.onNodeCreated;
        nodeType.prototype.onNodeCreated = function () {
            const result = original?.apply(this, arguments);
            for (const [role, widget, label] of [["first_frame", "image", "첫 프레임"], ["last_frame", "last_frame_image", "마지막 프레임"], ["person", "person_image", "인물 참조"], ["background", "background_image", "배경 참조"]]) {
                this.addWidget("button", `${label} 이미지 업로드`, null, () => {
                    const fileInput = document.createElement("input");
                    fileInput.type = "file"; fileInput.accept = "image/*";
                    fileInput.onchange = async () => {
                        const file = fileInput.files?.[0];
                        if (!file) return;
                        try {
                            const form = new FormData();
                            form.append("image", file); form.append("type", "input"); form.append("overwrite", "false");
                            const response = await api.fetchApi("/upload/image", { method: "POST", body: form });
                            if (!response.ok) throw new Error(`이미지 업로드 실패: HTTP ${response.status}`);
                            const image = await response.json();
                            setWidget(this, widget, image.subfolder ? `${image.subfolder}/${image.name}` : image.name);
                            setWidget(this, role, true); setWidget(this, "mode", "Reference → 영상");
                            report(this, `${label} 이미지 첨부됨`);
                        } catch (error) { alert(error.message); }
                    };
                    fileInput.click();
                }, { serialize: false });
            }
            this.addWidget("button", "Gemma 인터뷰 이미지·역할 가져오기", null, () => {
                try {
                    const state = gemmaVideoState();
                    const reference = state.reference;
                    const images = reference?.images || Object.fromEntries((reference?.roles || []).map(role => [role, { image: reference.image }]));
                    if (!Object.values(images).some(slot => slot?.image)) throw new Error("Gemma 영상 Reference 인터뷰에서 첨부한 이미지가 없습니다.");
                    for (const [role, widget] of [["first_frame", "image"], ["last_frame", "last_frame_image"], ["person", "person_image"], ["background", "background_image"]]) {
                        const image = images[role]?.image;
                        if (image && (image.type !== "input" || image.subfolder !== "gemma_interview" || !image.name || /[/\\]/.test(image.name))) throw new Error("Gemma 참조 이미지 경로가 올바르지 않습니다.");
                        setWidget(this, widget, image ? `${image.subfolder}/${image.name}` : "(이미지 선택 안 함)");
                        setWidget(this, role, !!image);
                    }
                    setWidget(this, "mode", "Reference → 영상");
                    report(this, "Gemma 이미지·역할 반영됨");
                } catch (error) { alert(error.message); }
            }, { serialize: false });
            this.addWidget("button", "Gemma 인터뷰 프롬프트 가져오기", null, () => {
                try {
                    const state = gemmaVideoState();
                    if (!state.positive_prompt?.trim()) throw new Error("저장된 Gemma 영상 프롬프트가 없습니다.");
                    const input = this.inputs?.find(item => item.name === "prompt");
                    const link = input?.link != null ? this.graph.links[input.link] : null;
                    let source = link ? this.graph.getNodeById(link.origin_id) : null;
                    const translator = source?.type === "QwenEndFrameTranslate" ? source : null;
                    if (translator) {
                        const request = translator.inputs?.find(item => item.name === "edit_request");
                        const upstream = request?.link != null ? this.graph.links[request.link] : null;
                        source = upstream ? this.graph.getNodeById(upstream.origin_id) : null;
                    }
                    if (source?.type !== "PrimitiveStringMultiline") throw new Error("직접 프롬프트 입력 노드(PrimitiveStringMultiline)를 prompt에 연결해 주세요.");
                    const manual = translator?.widgets?.find(item => item.name === "manual_translation");
                    if ((source.widgets.find(item => item.name === "value")?.value?.trim() || manual?.value?.trim()) && !confirm("현재 입력한 영상 프롬프트를 Gemma 인터뷰의 초안으로 바꿀까요?")) return;
                    setWidget(source, "value", state.positive_prompt);
                    if (manual) setWidget(translator, "manual_translation", "");
                    report(this, "Gemma 프롬프트 반영됨");
                } catch (error) { alert(error.message); }
            }, { serialize: false });
            this.size = [540, 850];
            return result;
        };
        const configure = nodeType.prototype.onConfigure;
        nodeType.prototype.onConfigure = function (data) {
            const result = configure?.apply(this, arguments);
            if (!data.properties?.role_images_version && !data.inputs?.some(input => input.name === "person_image")) {
                const image = this.widgets?.find(widget => widget.name === "image")?.value;
                for (const [role, name] of [["person", "person_image"], ["background", "background_image"]]) {
                    if (this.widgets?.find(widget => widget.name === role)?.value && image) setWidget(this, name, image);
                }
            }
            for (const [name, fallback] of [["shot_mode", "자동 · 요청 없으면 원테이크"], ["camera_mode", "강한 고정 · 앵글·화각 유지"]]) {
                const widget = this.widgets?.find(item => item.name === name);
                if (widget && !widget.options?.values?.includes(widget.value)) setWidget(this, name, fallback);
            }
            this.properties.role_images_version = 3;
            return result;
        };
    },
});
