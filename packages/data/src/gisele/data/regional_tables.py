"""The regional price tables, each a country's prices over the generic catalogue's. Packaged only,
outside PUBLISHED_TABLES, like 06's."""

from __future__ import annotations

from gisele.data.adapters import TableAdapter

COST_CATALOGUE_MOZ = TableAdapter("cost-catalogue-moz", "2025", "cost_catalogue_moz_2025.csv")
