from django.core.management.base import BaseCommand, CommandError

from leap.models import EvidenceSnippet


class Command(BaseCommand):
    help = "List evidence snippets whose offsets do not match their quote."

    def handle(self, *args, **options):
        snippets = EvidenceSnippet.objects.select_related("chunk")
        bad = [s for s in snippets.iterator() if not s.offsets_match_quote()]
        for snippet in bad:
            self.stdout.write(
                f"{snippet.id}: {snippet.field_name} "
                f"on record {snippet.extracted_record_id}"
            )
        if bad:
            raise CommandError(f"{len(bad)} snippet(s) have mismatched offsets")
