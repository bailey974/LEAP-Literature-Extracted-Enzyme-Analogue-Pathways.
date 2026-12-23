"""Folding a duplicate canonical enzyme or compound into the one that survives.

Every reference to an Enzyme or Compound is PROTECT or CASCADE, so a duplicate
cannot just be deleted: protected rows would block it, and cascading rows
(embeddings, fingerprints) would vanish silently. Each merge therefore moves
every referencing row onto the survivor first, writes an `EntityMerge` audit
row, then deletes the duplicate, all in one transaction.

The updates deliberately go through the default managers and never through
`Observation.objects.current()`: superseded observations are still evidence
and are still PROTECTed. Mentions are moved whatever state their record is in.

Adding a reference to `Enzyme` or `Compound` anywhere else means adding it
here too, or that entity silently becomes unmergeable. The tables covered
today are `Observation`, the two mention tables, `ProteinEmbedding`,
`CompoundFingerprint`, `EntityMerge`, `CandidateResult` and
`PredictionRequest`.
"""

from django.db import transaction
from django.db.models import Q

from leap.models import (
    CandidateResult,
    Compound,
    CompoundFingerprint,
    CompoundMention,
    EntityMerge,
    EntityType,
    Enzyme,
    EnzymeMention,
    Observation,
    PredictionRequest,
    ProteinEmbedding,
)


def _check_distinct(duplicate, survivor):
    if duplicate.pk == survivor.pk:
        raise ValueError("Cannot merge an entity into itself.")


def _check_no_clash(model, owner_field, key_field, duplicate, survivor, label):
    """Refuse when both entities hold a row that is unique on the same key.

    Each entity may have only one embedding per model version, one fingerprint
    per type, and one place in any one ranked list. Picking one to drop would
    lose data without anyone deciding to, so the caller must delete the
    unwanted one first.
    """
    survivor_keys = set(
        model.objects.filter(**{owner_field: survivor}).values_list(key_field, flat=True)
    )
    clashing = (
        model.objects.filter(**{owner_field: duplicate})
        .filter(**{f"{key_field}__in": survivor_keys})
        .values_list(key_field, flat=True)
    )
    clashing = list(clashing)
    if clashing:
        raise ValueError(
            f"Both entities have a {label} for {key_field} {clashing}; "
            f"delete one of them before merging."
        )


def merge_enzymes(
    duplicate: Enzyme, survivor: Enzyme, merged_by=None, reason: str = ""
) -> EntityMerge:
    _check_distinct(duplicate, survivor)
    with transaction.atomic():
        _check_no_clash(
            ProteinEmbedding, "enzyme", "model_version", duplicate, survivor, "embedding"
        )
        # (request, enzyme) is unique, so a request that ranked both ends of
        # the merge cannot absorb one into the other. True duplicates are the
        # likely case here: the same protein under two accessions scores twice
        # in one list.
        _check_no_clash(
            CandidateResult, "enzyme", "request", duplicate, survivor, "ranked result"
        )
        # update() is deliberate: only which entity is named changes, not the
        # evidence, so updated_at stays put. Do not loop over save().
        Observation.objects.filter(enzyme=duplicate).update(enzyme=survivor)
        EnzymeMention.objects.filter(resolved_to=duplicate).update(resolved_to=survivor)
        ProteinEmbedding.objects.filter(enzyme=duplicate).update(enzyme=survivor)
        CandidateResult.objects.filter(enzyme=duplicate).update(enzyme=survivor)
        # Earlier merges into the duplicate: without this, deleting it would
        # cascade away their audit rows.
        EntityMerge.objects.filter(merged_into_enzyme=duplicate).update(
            merged_into_enzyme=survivor
        )

        merge = EntityMerge.objects.create(
            entity_type=EntityType.ENZYME,
            merged_from_id=duplicate.pk,
            merged_from_repr=(
                f"{duplicate.name} | uniprot={duplicate.uniprot_accession} "
                f"| ec={duplicate.ec_number} | brenda={duplicate.brenda_id} "
                f"| organism_id={duplicate.organism_id} | source={duplicate.source}"
            ),
            merged_into_enzyme=survivor,
            merged_by=merged_by,
            reason=reason,
        )
        duplicate.delete()
    return merge


def merge_compounds(
    duplicate: Compound, survivor: Compound, merged_by=None, reason: str = ""
) -> EntityMerge:
    _check_distinct(duplicate, survivor)
    with transaction.atomic():
        _check_no_clash(
            CompoundFingerprint,
            "compound",
            "fingerprint_type",
            duplicate,
            survivor,
            "fingerprint",
        )
        # Merging the two ends of one reaction would leave a compound as its
        # own product. That is a curation call, not something to resolve here.
        if Observation.objects.filter(
            Q(substrate=duplicate, product=survivor)
            | Q(substrate=survivor, product=duplicate)
        ).exists():
            raise ValueError(
                "An observation has these two compounds as substrate and "
                "product; fix or delete it before merging."
            )
        # update() is deliberate: only which entity is named changes, not the
        # evidence, so updated_at stays put. Do not loop over save().
        # A compound can be cited as either end of a reaction.
        Observation.objects.filter(substrate=duplicate).update(substrate=survivor)
        Observation.objects.filter(product=duplicate).update(product=survivor)
        CompoundMention.objects.filter(resolved_to=duplicate).update(
            resolved_to=survivor
        )
        CompoundFingerprint.objects.filter(compound=duplicate).update(
            compound=survivor
        )
        # A request names its target at either end of the transformation, and
        # nothing is unique per request, so these are plain repointings.
        PredictionRequest.objects.filter(target_substrate=duplicate).update(
            target_substrate=survivor
        )
        PredictionRequest.objects.filter(target_product=duplicate).update(
            target_product=survivor
        )
        # Earlier merges into the duplicate: without this, deleting it would
        # cascade away their audit rows.
        EntityMerge.objects.filter(merged_into_compound=duplicate).update(
            merged_into_compound=survivor
        )

        merge = EntityMerge.objects.create(
            entity_type=EntityType.COMPOUND,
            merged_from_id=duplicate.pk,
            merged_from_repr=(
                f"{duplicate.name} | inchikey={duplicate.inchikey} "
                f"| smiles={duplicate.canonical_smiles} | chebi={duplicate.chebi_id} "
                f"| pubchem={duplicate.pubchem_cid} | source={duplicate.source}"
            ),
            merged_into_compound=survivor,
            merged_by=merged_by,
            reason=reason,
        )
        duplicate.delete()
    return merge
