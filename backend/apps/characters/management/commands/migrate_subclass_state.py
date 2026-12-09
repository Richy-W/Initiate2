from django.core.management.base import BaseCommand

from apps.characters.models import Character, CharacterSubclassState
from apps.characters.services.mechanics.subclass import (
    find_subclass_definition,
    load_class_content,
    subclass_slug_for,
    validate_subclass_definition,
    validate_subclass_timing,
)


class Command(BaseCommand):
    help = 'Infer and persist CharacterSubclassState rows for legacy characters missing subclass state.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Report inferred changes without saving them.',
        )

    def handle(self, *args, **options):
        dry_run = options['dry_run']
        created_count = 0

        characters_missing_state = Character.objects.exclude(
            id__in=CharacterSubclassState.objects.values_list('character_id', flat=True)
        ).select_related('character_class')

        for character in characters_missing_state:
            class_slug = subclass_slug_for(character.character_class.name)
            class_json = load_class_content(class_slug)
            inferred_subclass_slug = self._infer_subclass_slug(character, class_json)
            eligible, _ = validate_subclass_timing(character, class_json)

            self.stdout.write(
                f'Character {character.id} ({character.name}): class_slug={class_slug} '
                f'inferred_subclass_slug={inferred_subclass_slug}'
            )

            if dry_run:
                continue

            CharacterSubclassState.objects.create(
                character=character,
                class_slug=class_slug,
                subclass_slug=inferred_subclass_slug,
                class_content_version='2024.1',
                subclass_content_version='2024.1' if inferred_subclass_slug else '',
                warning_state=eligible and not inferred_subclass_slug,
            )
            created_count += 1

        if dry_run:
            self.stdout.write(self.style.WARNING(f'Dry run complete. {characters_missing_state.count()} characters would be updated.'))
        else:
            self.stdout.write(self.style.SUCCESS(f'Created subclass state for {created_count} characters.'))

    def _infer_subclass_slug(self, character, class_json) -> str | None:
        candidates = set()
        for feature in character.features or []:
            if not isinstance(feature, dict):
                continue
            if str(feature.get('source') or '').strip().lower() != 'subclass':
                continue
            name = str(feature.get('subclass_name') or '').strip()
            if not name:
                continue
            slug = subclass_slug_for(name)
            definition = find_subclass_definition(class_json, slug)
            if definition is not None and validate_subclass_definition(definition)[0]:
                candidates.add(slug)

        if len(candidates) == 1:
            return candidates.pop()
        return None
