"""Intent-based tool orchestration router for RecallDesk."""

from __future__ import annotations

from pydantic import BaseModel


class ToolRoutingPlan(BaseModel):
    intent: str
    use_memory: bool = True
    use_external_search: bool = False
    search_mode: str = "none"  # none | product_live | tech_reference | general_reference
    use_ticket_db: bool = False
    use_system_health: bool = False
    use_resolution_dna: bool = False
    use_knowledge_base: bool = False


class IntentToolRouter:
    """Selects minimal, task-appropriate tools for the customer's conversational intent."""

    def route(self, *, intent: str, is_technical: bool = False) -> ToolRoutingPlan:
        if intent == "greeting":
            return ToolRoutingPlan(intent=intent, use_memory=False)

        if intent == "product_purchase":
            return ToolRoutingPlan(
                intent=intent,
                use_memory=True,
                use_external_search=True,
                search_mode="product_live",
            )

        if intent == "ticket_status":
            return ToolRoutingPlan(
                intent=intent,
                use_memory=True,
                use_ticket_db=True,
                use_resolution_dna=True,
            )

        if intent == "memory_recall":
            return ToolRoutingPlan(
                intent=intent,
                use_memory=True,
                use_ticket_db=True,
            )

        if intent == "service_status":
            return ToolRoutingPlan(
                intent=intent,
                use_system_health=True,
            )

        if intent == "explanation":
            return ToolRoutingPlan(
                intent=intent,
                use_memory=False,
                use_external_search=True,
                search_mode="tech_reference" if is_technical else "general_reference",
                use_knowledge_base=True,
            )

        # troubleshooting, followup, dissatisfaction
        return ToolRoutingPlan(
            intent=intent,
            use_memory=True,
            use_external_search=is_technical,
            search_mode="tech_reference" if is_technical else "general_reference",
            use_ticket_db=True,
            use_resolution_dna=True,
            use_knowledge_base=True,
        )
