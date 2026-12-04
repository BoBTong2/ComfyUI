const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const assert = require("node:assert/strict");
const source = fs.readFileSync(path.join(__dirname, "../web/import_gemma.js"), "utf8").replace(/^import .*;\r?\n/gm, "");
const roles = ["first_frame", "last_frame", "person", "background"];
const images = Object.fromEntries(roles.map(role => [role, { image: { type: "input", subfolder: "gemma_interview", name: role + ".jpg" } }]));
let extension;
const alerts = [];
let acceptReplacement = true;
const context = vm.createContext({
    app: { registerExtension(value) { extension = value; } },
    localStorage: { getItem() { return JSON.stringify({media_type: "video", positive_prompt: "A woman walks by the window.", reference: {images}}); } },
    alert(message) { alerts.push(message); },
    confirm() { return acceptReplacement; },
});
vm.runInContext(source, context);
class Node {
    constructor() {
        this.widgets = ["image", "last_frame_image", "person_image", "background_image", "first_frame", "last_frame", "person", "background", "mode"].map(name => ({name, value: null, options: {values: []}}));
        this.graph = {change() {}};
        this.properties = {};
    }
    addWidget(type, name, value, callback) { this.widgets.push({type, name, value, callback}); }
    setDirtyCanvas() {}
}
extension.beforeRegisterNodeDef(Node, {name: "H3DirectVideoConditioning"});
const node = new Node();
node.onNodeCreated();
node.widgets.find(widget => widget.name === "Gemma 인터뷰 이미지·역할 가져오기").callback();
assert.deepEqual(alerts, []);
for (const [role, widget] of [["first_frame", "image"], ["last_frame", "last_frame_image"], ["person", "person_image"], ["background", "background_image"]]) {
    assert.equal(node.widgets.find(item => item.name === widget).value, `gemma_interview/${role}.jpg`);
    assert.equal(node.widgets.find(item => item.name === role).value, true);
}
assert.equal(node.widgets.filter(item => item.name.endsWith("이미지 업로드")).length, 4);
delete images.background;
node.widgets.find(widget => widget.name === "Gemma 인터뷰 이미지·역할 가져오기").callback();
assert.equal(node.widgets.find(item => item.name === "background_image").value, "(이미지 선택 안 함)");
assert.equal(node.widgets.find(item => item.name === "background").value, false);
const prompt = {id: 1, type: "PrimitiveStringMultiline", widgets: [{name: "value", value: ""}]};
const translator = {id: 32, type: "QwenEndFrameTranslate", inputs: [{name: "edit_request", link: 1}],
    widgets: [{name: "manual_translation", value: "Old manual English"}]};
const graph = {links: {1: {origin_id: 1}, 39: {origin_id: 32}},
    getNodeById(id) { return id === 1 ? prompt : translator; }, change() {}};
node.inputs = [{name: "prompt", link: 39}];
node.graph = graph;
const importPrompt = node.widgets.find(widget => widget.name === "Gemma 인터뷰 프롬프트 가져오기").callback;
acceptReplacement = false;
importPrompt();
assert.equal(prompt.widgets[0].value, "");
assert.equal(translator.widgets[0].value, "Old manual English");
acceptReplacement = true;
importPrompt();
assert.equal(prompt.widgets[0].value, "A woman walks by the window.");
assert.equal(translator.widgets[0].value, "");
prompt.widgets[0].value = "";
node.inputs[0].link = 1;
importPrompt();
assert.equal(prompt.widgets[0].value, "A woman walks by the window.");
assert.deepEqual(alerts, []);
console.log("H3_IMPORT_OK: role files and direct/translated prompt import; cancellation preserves edits; stale manual override cleared");
