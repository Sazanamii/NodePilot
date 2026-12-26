from typing import Any

from ..errors import WorkflowError
from ..workflow_editor.document import WorkflowDocument
from ..workflow_editor.registry import NodeRegistry
from ..workflow_editor.validation import validate_document
from .port_matcher import plan_connections


def auto_connect_workflow(
    workflow_path: str,
    apply: bool = False,
    base_hash: str | None = None,
    out_path: str | None = None,
    object_info_path: str | None = None,
    refresh_schema: bool = False,
) -> dict[str, Any]:
    """Preview missing required UI links and candidate sources. With apply=true,
    save only unique exact matches to a new draft via Patch. Pass the preview's
    revision as base_hash. Resolve remaining roles with explicit connect operations
    after inspecting the updated graph. Never replaces existing links or submits.
    """
    from ..workflow_editor.patch import apply_workflow_patch

    doc = WorkflowDocument.load(workflow_path)
    if base_hash is not None and base_hash != doc.revision:
        raise WorkflowError("工作流已变化，请重新预览连线")
    registry = NodeRegistry.load(object_info_path, refresh_schema)
    errors = validate_document(doc, registry, draft=True)
    gaps = plan_connections(doc, registry)
    operations = [gap["operation"] for gap in gaps if "operation" in gap]
    result = {
        "workflow_path": str(doc.path), "revision": doc.revision,
        "missing_count": len(gaps), "proposed_count": len(operations),
        "applied_count": 0, "output_path": None, "gaps": gaps, "errors": errors,
        "schema_source": registry.source,
    }
    if apply and operations and not errors:
        patch = apply_workflow_patch(workflow_path, operations, out_path=out_path,
                                     object_info_path=object_info_path,
                                     base_hash=doc.revision, draft=True)
        result.update(output_path=patch["output_path"], errors=patch["errors"],
                      applied_count=len(patch["changes"]), output_revision=patch["revision"],
                      valid=patch["valid"])
    result["remaining_count"] = len(gaps) - result["applied_count"]
    if result["applied_count"]:
        for gap in gaps:
            gap["applied"] = "operation" in gap
    return result
