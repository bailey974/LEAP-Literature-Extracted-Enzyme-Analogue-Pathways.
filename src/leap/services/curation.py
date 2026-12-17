"""The review transitions that decide what enters the validated dataset.

Approval and promotion are two steps. `Observation.enzyme` and `.substrate`
are non-null, so an approved record whose mentions are still unresolved has
nothing to point at, and inventing placeholder entities would create exactly
the duplicates the mention layer exists to prevent. So the Observation simply
does not exist until the last mention resolves.

This module is the only code that writes `ExtractedRecord.review_state` or
`Observation.is_current`. Every function runs in one transaction: a decision
without its observation, or a supersession that moved a record's state but not
its observation, would corrupt the dataset quietly.
"""

from itertools import chain

from django.db import transaction

from leap.models import (
    DataSource,
    ExtractedRecord,
    Observation,
    RejectionReason,
    ReviewDecision,
    ReviewDecisionType,
    ReviewState,
    normalise_text,
)

APPROVING_DECISIONS = [
    ReviewDecisionType.APPROVE,
    ReviewDecisionType.APPROVE_WITH_EDITS,
]


def _all_mentions_resolved(record: ExtractedRecord) -> bool:
    mentions = chain(record.enzymementions.all(), record.compoundmentions.all())
    return all(mention.is_resolved for mention in mentions)


def _resolved_entity(mentions, text):
    """The canonical entity a resolved mention of `text` points at."""
    if not text:
        return None
    wanted = normalise_text(text)
    for mention in mentions:
        if mention.normalised_text == wanted and mention.is_resolved:
            return mention.resolved_to
    return None


def _observation_fields(record: ExtractedRecord, observation_kwargs: dict) -> dict:
    """The fields of the Observation an approved record earns.

    The enzyme, substrate and product come from the record's own resolved
    mentions, matched on text: extraction writes the record and its mentions
    from one model response, so the strings agree. A caller that knows better,
    such as the review UI that rendered the mentions next to the fields, can
    pass any of the three itself. Provenance is not up to the caller.
    """
    enzyme_mentions = list(record.enzymementions.all())
    compound_mentions = list(record.compoundmentions.all())
    fields = {
        "enzyme": _resolved_entity(enzyme_mentions, record.enzyme_text),
        "substrate": _resolved_entity(compound_mentions, record.substrate_text),
        "product": _resolved_entity(compound_mentions, record.product_text),
        **observation_kwargs,
        "source": DataSource.LITERATURE,
        "extracted_record": record,
        "paper": record.paper,
    }
    if fields["enzyme"] is None or fields["substrate"] is None:
        raise ValueError(
            f"Record {record.pk} has no resolved mention matching its own "
            "enzyme and substrate text; pass enzyme= and substrate= instead."
        )
    return fields


def _supersede_earlier_runs(record: ExtractedRecord) -> None:
    """Retire the same experiment approved from an earlier run of this paper.

    Two papers reporting one pair are two pieces of evidence and both stay.
    Two runs over one paper are one experiment reported twice, and counting it
    twice would corrupt the observation counts, the graph's aggregated edges
    and the training set. The match key already begins with the paper id, so
    matching on it keeps this inside one paper. Nothing is deleted: the old
    rows are the before-and-after evidence for extraction accuracy.

    Call this only when `record` has just gained its Observation. The
    invariant is at most one current Observation per match key, and never
    zero while an approved record for that key exists: retiring the earlier
    row before the new one exists would deduplicate nothing and take a
    genuine reported experiment out of the dataset until a human gets round
    to resolving the mentions.
    """
    # Read the matches out before changing them: the loop body moves each one
    # out of the state the filter selects on.
    superseded = list(
        ExtractedRecord.objects.filter(
            match_key=record.match_key, review_state=ReviewState.APPROVED
        )
        .exclude(pk=record.pk)
        .exclude(extraction_run_id=record.extraction_run_id)
    )
    for earlier in superseded:
        earlier.review_state = ReviewState.SUPERSEDED
        earlier.save(update_fields=["review_state", "updated_at"])
        observation = Observation.objects.filter(extracted_record=earlier).first()
        if observation is not None:
            observation.is_current = False
            observation.save(update_fields=["is_current", "updated_at"])


def approve_record(
    record: ExtractedRecord,
    reviewer,
    field_changes: list[dict] | None = None,
    **observation_kwargs,
) -> ReviewDecision:
    """Approve a record, creating its Observation if one can exist yet.

    With every mention resolved the same transaction creates the Observation,
    the record becomes APPROVED, and the matching record from an earlier run
    of the same paper is retired. Otherwise the decision is still written, its
    `observation` stays null, and the record waits in APPROVED_UNRESOLVED for
    `promote_record`, which supersedes the earlier run when it creates the
    Observation.

    `observation_kwargs` carry the reviewed values a record does not hold in
    observation form: `activity` at the least, plus `negative_origin` for a
    negative result.
    """
    changes = field_changes or []
    with transaction.atomic():
        decision = ReviewDecision(
            extracted_record=record,
            reviewer=reviewer,
            decision=(
                ReviewDecisionType.APPROVE_WITH_EDITS
                if changes
                else ReviewDecisionType.APPROVE
            ),
            field_changes=changes,
        )
        decision.full_clean()
        if _all_mentions_resolved(record):
            decision.observation = Observation.objects.create(
                **_observation_fields(record, observation_kwargs)
            )
            record.review_state = ReviewState.APPROVED
        else:
            record.review_state = ReviewState.APPROVED_UNRESOLVED
        decision.save()
        record.save(update_fields=["review_state", "updated_at"])
        if decision.observation_id is not None:
            _supersede_earlier_runs(record)
        return decision


def promote_record(record: ExtractedRecord, **observation_kwargs) -> Observation:
    """Create the Observation for a record whose mentions have since resolved.

    The Observation is attached to the latest approving decision and the
    record moves to APPROVED. A record that already has one is returned
    unchanged, so a repeated call cannot double-count the experiment. Raises
    ValueError if the record was never approved, or if a mention is still
    unresolved.
    """
    with transaction.atomic():
        existing = Observation.objects.filter(extracted_record=record).first()
        if existing is not None:
            return existing
        if record.review_state != ReviewState.APPROVED_UNRESOLVED:
            raise ValueError(
                f"Record {record.pk} is {record.review_state}, not "
                f"{ReviewState.APPROVED_UNRESOLVED}."
            )
        if not _all_mentions_resolved(record):
            raise ValueError(f"Record {record.pk} still has unresolved mentions.")

        decision = (
            ReviewDecision.objects.filter(
                extracted_record=record, decision__in=APPROVING_DECISIONS
            )
            .order_by("-created_at", "-pk")
            .first()
        )
        if decision is None:
            raise ValueError(f"Record {record.pk} has no approving decision.")

        observation = Observation.objects.create(
            **_observation_fields(record, observation_kwargs)
        )
        decision.observation = observation
        decision.save(update_fields=["observation", "updated_at"])
        record.review_state = ReviewState.APPROVED
        record.save(update_fields=["review_state", "updated_at"])
        _supersede_earlier_runs(record)
        return observation


def reject_record(
    record: ExtractedRecord, reviewer, reason: RejectionReason, note: str = ""
) -> ReviewDecision:
    """Reject a record. Rejections carry no field changes (spec 7.3)."""
    with transaction.atomic():
        decision = ReviewDecision(
            extracted_record=record,
            reviewer=reviewer,
            decision=ReviewDecisionType.REJECT,
            rejection_reason=reason,
            note=note,
        )
        decision.full_clean()
        decision.save()
        record.review_state = ReviewState.REJECTED
        record.save(update_fields=["review_state", "updated_at"])
        return decision
