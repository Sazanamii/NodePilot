import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

const tab = crypto.randomUUID();

function snapshot() {
    const canvas = JSON.parse(JSON.stringify(app.graph.serialize()));
    if (canvas.version !== 0.4) throw Error("Expected ComfyUI UI 0.4");
    for (const node of canvas.nodes) {
        const live = app.graph.getNodeById(node.id);
        const widgets = (live?.widgets ?? []).filter(w => w.serialize !== false);
        const values = node.widgets_values;
        if (!Array.isArray(values) || !values.length) continue;
        if (node.widgets_values_named && Object.keys(node.widgets_values_named).length === values.length) continue;
        if (widgets.length !== values.length || widgets.some(w => !w.name) ||
            new Set(widgets.map(w => w.name)).size !== widgets.length) {
            throw Error("Unsupported widget mapping on node " + node.id);
        }
        node.widgets_values_named = Object.fromEntries(widgets.map((w, i) => [w.name, values[i]]));
    }
    return canvas;
}

let lastRead;
let batching = false;

function signature(canvas) {
    const nodes = canvas.nodes.map(n => [
        n.id, n.type, n.mode ?? 0, n.pos, n.widgets_values ?? [],
        n.properties?.nodepilot_pending_seeds ?? []
    ]).sort((a, b) => a[0] - b[0]);
    const links = canvas.links.map(link => link.slice(1, 5)).sort();
    return JSON.stringify([nodes, links]);
}

function write(detail, before) {
    if (!lastRead || !detail.tab || detail.token !== lastRead.token ||
        Date.now() - lastRead.time > 7000 || lastRead.graph !== app.graph || lastRead.raw !== JSON.stringify(before)) {
        throw Error("Canvas changed. Read again before applying.");
    }
    lastRead = null;
    const graph = app.graph;
    const expected = signature(detail.canvas);
    graph.beforeChange?.();
    try {
        if (graph.configure(structuredClone(detail.canvas))) throw Error("Missing node types");
        const actual = snapshot();
        if (signature(actual) !== expected) throw Error("Canvas round-trip mismatch");
        return actual;
    } catch (error) {
        graph.configure(before);
        throw error;
    } finally {
        graph.afterChange?.();
        app.canvas?.setDirty(true, true);
    }
}

async function queue(detail, before) {
    if (!Number.isSafeInteger(detail.count) || detail.count < 1 || app.processingQueue ||
        typeof app.queuePrompt !== "function") throw Error("Invalid batch or queue busy");
    let requestId;
    let queued = null;
    const started = ({detail: event}) => {
        if (requestId === undefined && event?.batchCount === detail.count) requestId = event.requestId;
    };
    const finished = ({detail: event}) => {
        if (requestId !== undefined && event?.requestId === requestId &&
            Number.isSafeInteger(event.batchCount)) queued = event.batchCount;
    };
    const jobs = [];
    const original = api.queuePrompt;
    const capture = async function(number, prompt, ...rest) {
        const ours = prompt?.workflow?.extra?.nodepilot_batch_id === detail.batch_id && detail.batch_id;
        const seeds = {};
        if (ours) {
            for (const [id, node] of Object.entries(prompt.output)) {
                const seed = node.inputs.seed ?? node.inputs.noise_seed;
                if (Number.isSafeInteger(seed)) seeds[id] = seed;
            }
        }
        const result = await original.call(this, number, prompt, ...rest);
        if (ours && result?.prompt_id) jobs.push({prompt_id: result.prompt_id, seeds});
        return result;
    };
    batching = true;
    try {
        write(detail, before);
        if (detail.batch_id && original) {
            app.graph.extra ??= {};
            app.graph.extra.nodepilot_batch_id = detail.batch_id;
            api.queuePrompt = capture;
        }
        api.addEventListener("promptQueueing", started);
        api.addEventListener("promptQueued", finished);
        try {
            await app.queuePrompt(0, detail.count);
        } catch {
            // A failed request may already have submitted some jobs. Never retry here.
        }
        return {queued, jobs};
    } finally {
        if (api.queuePrompt === capture) api.queuePrompt = original;
        if (detail.batch_id && app.graph.extra?.nodepilot_batch_id === detail.batch_id)
            delete app.graph.extra.nodepilot_batch_id;
        api.removeEventListener("promptQueueing", started);
        api.removeEventListener("promptQueued", finished);
        batching = false;
    }
}

app.registerExtension({
    name: "NodePilot.Canvas",
    setup() {
        api.addEventListener("nodepilot.canvas", async ({ detail }) => {
            if (document.hidden || (detail.tab && detail.tab !== tab)) return;
            let result;
            try {
                if (batching) throw Error("Native batch submission in progress");
                const canvas = snapshot();
                if (detail.action === "read") {
                    const token = crypto.randomUUID();
                    lastRead = {token, time: Date.now(), graph: app.graph, raw: JSON.stringify(canvas)};
                    result = {canvas, token, nativeBatch: true};
                } else if (detail.action === "queue") {
                    result = await queue(detail, canvas);
                } else if (detail.action === "apply") {
                    result = {canvas: write(detail, canvas)};
                } else {
                    throw Error("Unknown bridge request");
                }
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
