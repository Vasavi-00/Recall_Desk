"""Backwards-compatible agent entrypoint and interactive CLI delegating to app.agents.agent."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_BACKEND_DIR = Path(__file__).resolve().parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.agents.agent import AgentResponse, SupportAgent
from app.memory.memory import close_shared_memory_client
from feedback import record_feedback


def run_agent(
    customer_name: str,
    customer_message: str,
    *,
    force_reflection: bool = False,
    store_interaction: bool = True,
) -> AgentResponse:
    """Run the full structured SupportAgent pipeline for a customer message."""
    if not customer_name or not customer_name.strip():
        raise ValueError("Customer name cannot be empty")
    if not customer_message or not customer_message.strip():
        raise ValueError("Customer message cannot be empty")

    agent = SupportAgent()
    return agent.generate_response_sync(
        customer_name=customer_name.strip(),
        customer_message=customer_message.strip(),
        force_reflection=force_reflection,
        store_interaction=store_interaction,
    )


def generate_response(customer_name: str, customer_message: str) -> str:
    """Generate a personalized customer support response and return the customer-facing text."""
    return run_agent(customer_name, customer_message).customer_message


def _interactive_cli(customer_name: str, force_reflection: bool) -> None:
    print(f"\nRecallDesk Interactive Agent — Customer: {customer_name}")
    print("Type your message (or 'quit' to exit).\n")
    while True:
        try:
            msg = input("Customer > ").strip()
        except EOFError:
            break
        if not msg or msg.lower() in {"quit", "exit"}:
            break
        res = run_agent(customer_name, msg, force_reflection=force_reflection)
        print(f"\nRecallDesk [{res.issue_category} | confidence={res.confidence}] > {res.customer_message}")
        print(f"  Recommended Action : {res.recommended_action}")
        print(f"  Rationale          : {res.reason_for_recommendation}")
        if res.blocked_failed_solutions:
            print(f"  Blocked Failures   : {', '.join(res.blocked_failed_solutions)}")
        if res.escalation_recommended:
            print(f"  Escalation Alert   : {res.escalation_reason}")

        fb = input("\nRecord feedback? [successful / failed / attempted / not_tried / needs_more_help / skip] > ").strip().lower()
        if fb in {"successful", "failed", "attempted", "not_tried", "needs_more_help"}:
            stmt = input("Optional customer statement > ").strip() or None
            status = record_feedback(
                customer_name=customer_name,
                solution=res.recommended_action,
                outcome=fb,
                issue=msg[:120],
                customer_statement=stmt,
            )
            print(f"  Saved verified outcome: {status}\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="RecallDesk persistent-memory AI support agent")
    parser.add_argument("--customer", default="Sarah Lee", help="Customer display name")
    parser.add_argument("--message", default="What should I try next to fix my login problem?")
    parser.add_argument("--reflect", action="store_true", help="Force Hindsight memory reflection")
    parser.add_argument("--interactive", action="store_true", help="Launch interactive CLI chat + feedback loop")
    args = parser.parse_args()

    try:
        if args.interactive:
            _interactive_cli(args.customer, args.reflect)
        else:
            result = run_agent(args.customer, args.message, force_reflection=args.reflect)
            print("\nRecallDesk AI Response:\n")
            print(result.customer_message)
            print(f"\n[Category: {result.issue_category} | Next Step: {result.recommended_action}]")
            if result.blocked_failed_solutions:
                print(f"[Blocked Failed Solutions: {', '.join(result.blocked_failed_solutions)}]")
    except Exception as exc:
        print("\nAgent error:", exc)
    finally:
        close_shared_memory_client()
