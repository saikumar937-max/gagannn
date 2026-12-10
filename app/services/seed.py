"""Startup demo data seeder (text-only items with at least two matching pairs)."""

from app.agents.orchestrator import AgentOrchestrator
from app.logging_config import get_logger
from app.repositories.base import ItemRepository
from app.services.seed_data import build_seed_reports

logger = get_logger(__name__)


def seed_demo_data(items_repo: ItemRepository, orchestrator: AgentOrchestrator) -> int:
    """Seed 10 realistic campus reports when empty; returns count of newly created items."""
    if items_repo.count_all() > 0:
        return 0

    created_ids: list[str] = []
    for report in build_seed_reports():
        item, _ = orchestrator.submit_report(report, allow_text_only_found=True)
        created_ids.append(item.id)

    for item_id in created_ids:
        orchestrator.run_matching_for_item(item_id)

    logger.info(
        "Seeded demo campus items",
        extra={"extra_data": {"seeded_count": len(created_ids)}},
    )
    return len(created_ids)
