"""Report enzyme-substrate pairs counted more than once in one paper.

Supersession keys on `ExtractedRecord.match_key`, which is built from the
strings the model produced, so two records that resolve to the same enzyme and
the same compound escape it whenever the wording differs -- "BPA" and
"bisphenol A", or a reviewer's correction to `enzyme_text`. This command keys
on the *resolved* entities instead, which is the thing double-counting
actually corrupts: the observation counts, the graph's aggregated `:TESTED_ON`
edge and the training set.

It is deliberately detection and not policy. Whether two reports of one pair
in one paper are one experiment or two -- a pH series is two -- is a curation
question nobody has answered yet, so this makes the problem visible instead of
guessing at it.
"""

from django.core.management.base import BaseCommand, CommandError
from django.db.models import Count

from leap.models import Observation

KEY_FIELDS = ("paper_id", "enzyme_id", "substrate_id")


class Command(BaseCommand):
    help = (
        "List (paper, enzyme, substrate) triples with more than one current "
        "observation."
    )

    def handle(self, *args, **options):
        duplicates = (
            Observation.objects.current()
            # Only rows that cite a paper. Imported and synthetic rows have no
            # paper, so without this they all collapse into one paper_id=None
            # group and the second synthetic negative for any pair reads as a
            # duplicate. Double-counting one paper's experiment is the thing
            # being looked for; a generator making two rows is not.
            .filter(paper__isnull=False)
            .values(*KEY_FIELDS)
            .annotate(count=Count("id"))
            .filter(count__gt=1)
            .order_by(*KEY_FIELDS)
        )
        for group in duplicates:
            self.stdout.write(
                f"paper {group['paper_id']} enzyme {group['enzyme_id']} "
                f"substrate {group['substrate_id']}: "
                f"{group['count']} current observations"
            )
        total = len(duplicates)
        if total:
            raise CommandError(
                f"{total} enzyme-substrate pair(s) are counted more than once"
            )
        self.stdout.write("No duplicated current observations.")
