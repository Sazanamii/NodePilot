import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import vm from "node:vm";

const bridge = readFileSync("src/nodepilot/workflow/canvas_bridge/custom_nodes/nodepilot_bridge/web/bridge.js", "utf8");
let listener;
let response;
const node = {id: 1, type: "KSampler", widgets_values: [42, "fixed", 20]};
const graph = {version: 0.4, nodes: [node], links: []};
const live = {widgets: ["seed", "control_after_generate", "steps"].map((name,i) =>
    ({name, value:node.widgets_values[i]}))};
const app = {
    registerExtension(ext) { ext.setup(); },
    graph: {serialize: () => graph, getNodeById: () => live}
};
const api = {
    addEventListener(name, fn) { listener = fn; },
    async fetchApi(url, options) { response = JSON.parse(options.body); }
};
const document = {hidden:false};
vm.runInNewContext(bridge.replace(/^import .*;$/gm,""), {app, api, document, crypto, structuredClone});
await listener({detail:{action:"read",nonce:"test"}});
assert.equal(response.canvas.nodes[0].widgets_values_named.steps,20);
assert.equal(node.widgets_values_named,undefined);
const first = response;
await listener({detail:{action:"read",tab:"wrong"}});
assert.equal(first,response);
document.hidden = true;
await listener({detail:{action:"read"}});
assert.equal(first,response);
document.hidden = false;
app.graph.configure = data => {Object.assign(graph, data); return false;};
const update = structuredClone(first.canvas);
update.nodes[0].widgets_values[2] = 30;
update.nodes[0].widgets_values_named.steps = 30;
const apply = {action:"apply",tab:first.tab,token:first.token,canvas:update};
node.pos = [1,2];
await listener({detail:apply});
assert.match(response.error,/changed/);
assert.equal(node.widgets_values[2],20);
await listener({detail:{action:"read"}});
apply.token = response.token;
await listener({detail:apply});
assert.equal(response.canvas.nodes[0].widgets_values_named.steps,30);
await listener({detail:apply});
assert.match(response.error,/changed/);
await listener({detail:{action:"read"}});
apply.token = response.token;
app.graph.configure = data => {Object.assign(graph,data); return data.nodes[0].widgets_values[2] === 31;};
update.nodes[0].widgets_values[2] = 31;
await listener({detail:apply});
assert.match(response.error,/Missing/);
assert.equal(graph.nodes[0].widgets_values[2],30);
