"""Wearable device integrations — Vitality Signal engine + device providers."""

from app.wearables.vitality import (
    compute_vitality_signal,
    get_or_sync_vitality,
    get_edge_declaration,
    get_today_edge,
)
