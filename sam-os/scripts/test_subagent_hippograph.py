from __future__ import annotations

import asyncio
import csv
import io
import json
import sys
import tempfile
import time
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from memory.episodic_graph import EpisodicMemory
from subagents.dataset_ingestor import ingest_subagent_dataset, list_subagent_datasets


class _MockDistillerClient:
    async def generate(self, prompt: str, system_prompt: str = "") -> str:
        return json.dumps({
            "memory_nodes": [
                {
                    "summary": "Customer Alice reported battery drain on ProMax after firmware update and requested refund check for ORD-771.",
                    "category": "order_issue",
                    "entities": ["Alice", "ProMax", "ORD-771"],
                    "relations": [["Alice", "REPORTED_ISSUE_ON", "ProMax"]],
                }
            ]
        })


async def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        mem_dir = Path(tmp) / "agent_mem"
        mem_dir.mkdir(parents=True, exist_ok=True)

        # 1. Build a 2,500-row CSV catalog (large dataset benchmark)
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["sku", "product", "category", "warranty", "price", "notes"])
        for i in range(1, 2500):
            writer.writerow([
                f"SKU-{i:04d}",
                f"CatalogItem {i}",
                "Accessories",
                "6 Months",
                f"${10 + (i % 50)}",
                "Standard accessory coverage and 14-day return window.",
            ])
        writer.writerow([
            "PROMX-999",
            "ProMax Ultra Headset",
            "Audio",
            "24 Months Gold Replacement",
            "$299",
            "Includes express 48-hour courier replacement if battery drops below 70%.",
        ])

        ingest_res = ingest_subagent_dataset(
            mem_dir=mem_dir,
            raw_bytes=buf.getvalue().encode("utf-8"),
            filename="support_catalog.csv",
            dataset_name="Support Catalog",
        )
        assert ingest_res["chunks_indexed"] == 2500, f"Expected 2500 chunks, got {ingest_res}"
        manifests = list_subagent_datasets(mem_dir)
        assert len(manifests) == 1 and manifests[0]["name"] == "Support Catalog"

        ep = EpisodicMemory(db_dir=str(mem_dir))
        t0 = time.time()
        kn_hits = ep.recall("What is the warranty for ProMax Ultra Headset battery replacement?", top_k=5, scopes=["knowledge"])
        recall_ms = (time.time() - t0) * 1000.0
        assert any("ProMax Ultra Headset" in h["content"] for h in kn_hits), f"Missed ProMax in {kn_hits}"
        assert all(h["immortal"] is True for h in kn_hits)
        print(f"2,500-row Knowledge HippoGraph ingest={ingest_res['elapsed_ms']}ms, 2-stage recall={recall_ms:.2f}ms OK")

        # 2. Store strictly isolated per-sender memories sharing the entity keyword "ProMax"
        ep.store(
            "User A private complaint: Serial SN-ALICE-001 ProMax overheated on Tuesday, refund approved $299.",
            entities=["ProMax", "SN-ALICE-001", "refund"],
            scope="sender:whatsapp:+911111",
        )
        ep.store(
            "User B inquiry: Bob asked about dark blue ProMax ear cushions shipping ETA.",
            entities=["ProMax", "Bob", "cushions"],
            scope="sender:whatsapp:+912222",
        )

        # Verify User B NEVER sees User A's serial/complaint even when sharing entity "ProMax"
        hits_b = ep.recall("ProMax refund SN-ALICE-001 cushions", top_k=10, scopes=["knowledge", "sender:whatsapp:+912222"])
        joined_b = "\n".join(h["content"] for h in hits_b)
        assert "SN-ALICE-001" not in joined_b and "User A private" not in joined_b, f"CROSS-USER LEAKAGE: {joined_b}"
        assert any("ProMax Ultra Headset" in h["content"] for h in hits_b)
        assert any("Bob asked" in h["content"] for h in hits_b)

        # Verify User A sees knowledge + User A's private memory, never User B
        hits_a = ep.recall("ProMax cushions refund SN-ALICE-001", top_k=10, scopes=["knowledge", "sender:whatsapp:+911111"])
        joined_a = "\n".join(h["content"] for h in hits_a)
        assert "Bob asked" not in joined_a, f"CROSS-USER LEAKAGE INTO A: {joined_a}"
        assert "SN-ALICE-001" in joined_a

        # 3. Scoped unread chat buffer + async HippoGraph distillation
        ep.add_chat_message("user", "Hi, my ProMax drains fast", scope="sender:whatsapp:+911111")
        ep.add_chat_message("assistant", "Could you share your order ID?", scope="sender:whatsapp:+911111")
        ep.add_chat_message("user", "Order ORD-771 after firmware update", scope="sender:whatsapp:+911111")
        ep.add_chat_message("assistant", "Checking warranty eligibility for ORD-771 now.", scope="sender:whatsapp:+911111")

        distilled = await ep.consolidate_unread_chats_if_needed(
            _MockDistillerClient(),
            scope="sender:whatsapp:+911111",
            threshold=4,
            speaker_user="Alice",
            speaker_assistant="SupportBot",
        )
        assert len(distilled) == 1
        assert "ORD-771" in distilled[0]["summary"]
        _, remaining_unread = ep.get_unread_chat_history(limit=10, scope="sender:whatsapp:+911111")
        assert remaining_unread == 0

        # Ensure distilled ORD-771 recalls in User A, NOT in User B
        assert any("ORD-771" in h["content"] for h in ep.recall("ORD-771", top_k=5, scopes=["sender:whatsapp:+911111"]))
        assert not any("ORD-771" in h["content"] for h in ep.recall("ORD-771", top_k=5, scopes=["sender:whatsapp:+912222"]))

        # 4. Scoped clear removes ONLY User A without touching User B or Knowledge
        cleared = ep.clear_scope("sender:whatsapp:+911111")
        assert cleared["episodes_deleted"] >= 2 and cleared["chats_deleted"] == 4
        assert any("ProMax Ultra Headset" in h["content"] for h in ep.recall("ProMax Ultra Headset", top_k=3, scopes=["knowledge"]))
        assert any("Bob asked" in h["content"] for h in ep.recall("Bob cushions", top_k=3, scopes=["sender:whatsapp:+912222"]))

        print("ALL SUBAGENT HIPPOGRAPH 2-SCOPE SCALE & ISOLATION TESTS PASSED")


if __name__ == "__main__":
    asyncio.run(main())
