"""Log of syncs from the relational data to the Neo4j graph.

The graph is a projection of the relational data. The projection is design
only for now, so nothing writes this table yet; it exists so the migration
does.
"""

from django.db import models

from .base import TimeStamped
from .enums import GraphSyncMode, JobStatus


class GraphSyncLog(TimeStamped):
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    mode = models.CharField(max_length=20, choices=GraphSyncMode.choices)
    nodes_written = models.PositiveIntegerField(default=0)
    relationships_written = models.PositiveIntegerField(default=0)
    status = models.CharField(
        max_length=20, choices=JobStatus.choices, default=JobStatus.PENDING
    )
    error_message = models.TextField(blank=True)

    def __str__(self):
        return f"{self.mode} sync ({self.status})"
