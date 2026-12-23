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

from contextlib import contextmanager

from django.db import models, transaction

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


@contextmanager
def _review_transition(record: ExtractedRecord):
    """Run one transition, rolling the record back with the database.

    `review_state` is assigned on the caller's instance before it is written,
    so if anything later in the transition fails the instance would otherwise
    be left claiming a state the database never took, and a view that catches
    the error and re-renders from that instance would show it.
    """
    previous_state = record.review_state
    try:
        with transaction.atomic():
            yield
    except Exception:
        record.review_state = previous_state
        raise


def _existing_observation(record: ExtractedRecord):
    """The Observation this record has already earned, if any."""
    return Observation.objects.filter(extracted_record=record).first()


def _resolved_entity(mentions, text):
    """The canonical entity a resolved mention of `text` points at."""
    if not text:
        return None
    wanted = normalise_text(text)
    for mention in mentions:
        if mention.normalised_text == wanted and mention.is_resolved:
            return mention.resolved_to
    return None


def _resolved_entities(record: ExtractedRecord, observation_kwargs: dict) -> dict:
    """The enzyme, substrate and product an Observation would point at.

    They come from the record's own resolved mentions, matched on text:
    extraction writes the record and its mentions from one model response, so
    the strings agree. A caller that knows better, such as the review UI that
    rendered the mentions next to the fields, can pass any of the three
    itself. Any that stays unresolved comes back as None.
    """
    enzyme_mentions = list(record.enzymementions.all())
    compound_mentions = list(record.compoundmentions.all())
    entities = {
        "enzyme": _resolved_entity(enzyme_mentions, record.enzyme_text),
        "substrate": _resolved_entity(compound_mentions, record.substrate_text),
        "product": _resolved_entity(compound_mentions, record.product_text),
    }
    for name in entities:
        if name in observation_kwargs:
            entities[name] = observation_kwargs[name]
    return entities


def _can_create_observation(record: ExtractedRecord, observation_kwargs: dict) -> bool:
    """Whether the Observation this record earns can exist yet.

    Only the enzyme and the substrate decide it, because they are the only
    non-null entity fields on `Observation`. An unidentified metabolite is the
    normal case in a degradation paper -- which is why `product` is nullable
    and why name-only compounds are allowed at all -- so waiting on a product
    mention nobody can resolve would park a complete record for good.
    """
    entities = _resolved_entities(record, observation_kwargs)
    return entities["enzyme"] is not None and entities["substrate"] is not None


def _observation_fields(record: ExtractedRecord, observation_kwargs: dict) -> dict:
    """The fields of the Observation an approved record earns.

    Provenance is not up to the caller: source, paper and extracted_record are
    fixed here whatever was passed in.
    """
    fields = {
        **_resolved_entities(record, observation_kwargs),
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


def _storable_verdict(observation_kwargs: dict) -> dict:
    """The approval-time observation values that keep as JSON.

    Entity arguments are dropped: they are rows, not JSON, and by promotion
    time the mentions have resolved, so the enzyme, substrate and product are
    read off them again then. What is left is the reviewer's own judgement --
    `activity`, `negative_origin`, the assay conditions -- which exists
    nowhere else, since `ExtractedRecord` holds only the model's guess.
    """
    return {
        name: value
        for name, value in observation_kwargs.items()
        if not isinstance(value, models.Model)
    }


def _run_order(record: ExtractedRecord):
    """Sort key putting the older extraction run first.

    The id breaks a tie, because two runs started in the same clock tick still
    have to order the same way for everyone who asks.
    """
    run = record.extraction_run
    return (run.created_at, run.pk)


def _retire(record: ExtractedRecord) -> None:
    """Move a record and its Observation out of the current dataset."""
    record.review_state = ReviewState.SUPERSEDED
    record.save(update_fields=["review_state", "updated_at"])
    # An APPROVED record always has its Observation, since that state is only
    # ever written alongside one. Reading it through the reverse accessor lets
    # a breach of that surface instead of silently skipping the flip and
    # leaving retired data in the dataset.
    observation = record.observation
    observation.is_current = False
    observation.save(update_fields=["is_current", "updated_at"])


def _supersede_earlier_runs(record: ExtractedRecord) -> None:
    """Keep only the newest run's reading of one experiment current.

    Two papers reporting one pair are two pieces of evidence and both stay.
    Two runs over one paper are one experiment reported twice, and counting it
    twice would corrupt the observation counts, the graph's aggregated edges
    and the training set. The match key already begins with the paper id, so
    matching on it keeps this inside one paper. Nothing is deleted: the old
    rows are the before-and-after evidence for extraction accuracy.

    Direction follows the runs, not the reviewers. A rerun happens because the
    model improved, so the newer run's record wins however the review queue
    was worked through: approving an older run's record after a newer one has
    already been approved retires the record being approved, not the better
    extraction. A reviewer's work is not thrown away either way -- the
    Observation exists, it is simply not current.

    Call this only when `record` has just gained its Observation. Retiring the
    earlier row before the new one exists would deduplicate nothing and take a
    genuine reported experiment out of the dataset until a human got round to
    resolving the mentions.

    What this guarantees is not one current Observation per match key, but
    that all current observations for a key come from a single run, the newest
    approved one. A run that reports the same pair twice leaves both of them
    current, and that is deliberate -- see
    `test_a_matching_record_in_the_same_run_is_not_superseded`. Deciding
    whether those are one experiment or two is a curation question the match
    key cannot answer, and `check_duplicate_observations` reports them.
    """
    # Read the matches out before changing them: retiring one moves it out of
    # the state the filter selects on.
    matching = list(
        ExtractedRecord.objects.filter(
            match_key=record.match_key, review_state=ReviewState.APPROVED
        )
        .exclude(pk=record.pk)
        .exclude(extraction_run_id=record.extraction_run_id)
        .select_related("extraction_run")
    )
    order = _run_order(record)
    if any(_run_order(other) > order for other in matching):
        _retire(record)
        return
    for earlier in matching:
        _retire(earlier)


def _restore_superseded_run(record: ExtractedRecord) -> None:
    """Bring back the run that `record` replaced, now that it has been undone.

    The earlier run was retired only because this record replaced it. Once
    this record is rejected, nothing else covers that experiment, so the most
    recent superseded run becomes current again. Records of that run are all
    restored, since a run may report one pair more than once.
    """
    retired = list(
        ExtractedRecord.objects.filter(
            match_key=record.match_key, review_state=ReviewState.SUPERSEDED
        ).select_related("extraction_run")
    )
    if not retired:
        return
    latest_run_id = max(retired, key=_run_order).extraction_run_id
    for earlier in retired:
        if earlier.extraction_run_id != latest_run_id:
            continue
        earlier.review_state = ReviewState.APPROVED
        earlier.save(update_fields=["review_state", "updated_at"])
        observation = earlier.observation
        observation.is_current = True
        observation.save(update_fields=["is_current", "updated_at"])


def approve_record(
    record: ExtractedRecord,
    reviewer,
    field_changes: list[dict] | None = None,
    **observation_kwargs,
) -> ReviewDecision:
    """Approve a record, creating its Observation if one can exist yet.

    With the enzyme and substrate mentions resolved the same transaction
    creates the Observation, the record becomes APPROVED, and the matching
    record from another run of the same paper is retired (spec 7.4). Otherwise
    the decision is still written, its `observation` stays null, and the
    record waits in APPROVED_UNRESOLVED for `promote_record`, which supersedes
    the other run when it creates the Observation.

    `observation_kwargs` carry the reviewed values a record does not hold in
    observation form: `activity` at the least, plus `negative_origin` for a
    negative result. They are kept on the decision as
    `intended_observation` so a deferred approval does not lose the
    reviewer's verdict. Raises ValueError for a record whose Observation is
    already current; one retracted by a later rejection is reinstated instead.
    """
    changes = field_changes or []
    with _review_transition(record):
        existing = _existing_observation(record)
        if existing is not None and existing.is_current:
            raise ValueError(
                f"Record {record.pk} already has an observation. Approving it "
                "again would try to record the same experiment twice."
            )
        decision = ReviewDecision(
            extracted_record=record,
            reviewer=reviewer,
            decision=(
                ReviewDecisionType.APPROVE_WITH_EDITS
                if changes
                else ReviewDecisionType.APPROVE
            ),
            field_changes=changes,
            intended_observation=_storable_verdict(observation_kwargs),
        )
        decision.full_clean()
        if existing is not None:
            # A retracted approval, approved again: reinstate that row rather
            # than recording the experiment a second time. The link moves to
            # this decision, since `observation` is a OneToOne and the latest
            # decision is the one that counts.
            # The new verdict applies too: the reviewer may have changed their
            # mind about the result, and keeping the old one would file a
            # reported negative as a positive.
            for name, value in observation_kwargs.items():
                setattr(existing, name, value)
            existing.is_current = True
            existing.save()
            ReviewDecision.objects.filter(observation=existing).update(
                observation=None
            )
            decision.observation = existing
            record.review_state = ReviewState.APPROVED
        elif _can_create_observation(record, observation_kwargs):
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
    unchanged, so a repeated call cannot double-count the experiment.

    The observation fields default to the `intended_observation` the reviewer
    supplied at approval time, since `ExtractedRecord` holds only the model's
    guess at the activity and nothing else remembers the verdict. Anything
    passed here wins over that, so a second look before promotion can still
    change the call. Raises ValueError if the record was never approved, or if
    the enzyme or substrate mention is still unresolved.
    """
    with _review_transition(record):
        existing = _existing_observation(record)
        if existing is not None:
            return existing
        if record.review_state != ReviewState.APPROVED_UNRESOLVED:
            raise ValueError(
                f"Record {record.pk} is {record.review_state}, not "
                f"{ReviewState.APPROVED_UNRESOLVED}."
            )

        decision = (
            ReviewDecision.objects.filter(
                extracted_record=record, decision__in=APPROVING_DECISIONS
            )
            .order_by("-created_at", "-pk")
            .first()
        )
        if decision is None:
            raise ValueError(f"Record {record.pk} has no approving decision.")

        observation_kwargs = {**decision.intended_observation, **observation_kwargs}
        if not _can_create_observation(record, observation_kwargs):
            raise ValueError(
                f"Record {record.pk} still has no resolved enzyme and "
                "substrate mention."
            )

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
    """Reject a record. Rejections carry no field changes (spec 7.3).

    Rejecting a record that was approved earlier retracts that approval: the
    latest decision wins (spec 7.3), so its Observation leaves the current
    dataset. The row itself is kept -- it is the before/after evidence for the
    extraction-accuracy comparison -- and re-approving reinstates it.
    """
    with _review_transition(record):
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
        observation = _existing_observation(record)
        if observation is not None and observation.is_current:
            observation.is_current = False
            observation.save(update_fields=["is_current", "updated_at"])
            _restore_superseded_run(record)
        return decision
