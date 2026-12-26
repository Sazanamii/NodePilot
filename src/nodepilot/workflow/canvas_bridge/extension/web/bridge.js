import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

const tab = crypto.randomUUID();

function snapshot() {
    const canvas = structuredClone(app.graph.serialize());
    if (canvas.version !== 0.4) throw Error("Expected ComfyUI UI 0.4");
    for (const node of canvas.nodes) {
        const live = app.graph.getNodeById(node.id);
        const widgets = (live?.widgets ?? []).filter(w => w.options?.serialize !== false);
        const values = node.widgets_values;
        if (!Array.isArray(values) || !values.length) continue;
        if (widgets.length !== values.length || widgets.some(w => !w.name) ||
            new Set(widgets.map(w => w.name)).size !== widgets.length) {
            throw Error("Unsupported widget mapping on node " + node.id);
        }
        node.widgets_values_named = Object.fromEntries(widgets.map((w, i) => [w.name, values[i]]));
    }
    return canvas;
}

app.registerExtension({
    name: "NodePilot.Canvas",
    setup() {
        api.addEventListener("nodepilot.canvas", async ({ detail }) => {
            if (document.hidden || (detail.tab && detail.tab !== tab)) return;
            let result;
            try {
                result = { canvas: snapshot() };
            } catch (err) {
                result = { error: String(err) };
            }
            await api.fetchApi("/nodepilot/reply", {
                method: "POST",
                headers: { "Content-Type": "application/json", "X-NodePilot": "1" },
                body: JSON.stringify({ nonce: detail.nonce, tab, ...result })
            });
        });
    }
});
