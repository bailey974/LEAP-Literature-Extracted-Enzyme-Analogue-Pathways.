from django.core.management.base import BaseCommand, CommandError

from leap.models import Compound, Enzyme
from leap.services.merge import merge_compounds, merge_enzymes

KINDS = {
    "enzyme": (Enzyme, merge_enzymes),
    "compound": (Compound, merge_compounds),
}


class Command(BaseCommand):
    help = "Merge a duplicate enzyme or compound into the one that survives."

    def add_arguments(self, parser):
        parser.add_argument("kind", choices=sorted(KINDS))
        parser.add_argument("duplicate_id", type=int)
        parser.add_argument("survivor_id", type=int)
        parser.add_argument("--reason", default="")

    def handle(self, *args, **options):
        model, merge = KINDS[options["kind"]]
        try:
            duplicate = model.objects.get(pk=options["duplicate_id"])
            survivor = model.objects.get(pk=options["survivor_id"])
            result = merge(duplicate, survivor, reason=options["reason"])
        except (model.DoesNotExist, ValueError) as error:
            raise CommandError(str(error))
        self.stdout.write(
            f"Merged {options['kind']} {result.merged_from_id} into "
            f"{options['survivor_id']} (merge record {result.id})."
        )
