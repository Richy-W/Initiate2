from __future__ import annotations

import json
from pathlib import Path

from apps.characters.models import FeatureUsageState

CONTENT_VERSION = '2024.1'


def _content_root() -> Path:
    return Path(__file__).resolve().parents[5] / 'api' / 'content' / 'classes'


def load_class_content(class_slug: str) -> dict:
    path = _content_root() / f'{class_slug}.json'
    if not path.exists():
        return {}
    try:
        with path.open('r', encoding='utf-8') as fp:
            return json.load(fp)
    except Exception:
        return {}


def find_subclass_definition(class_json: dict, subclass_slug: str) -> dict | None:
    for entry in class_json.get('subclasses') or []:
        if not isinstance(entry, dict):
            continue
        slug = subclass_slug_for(entry.get('name', ''))
        if slug == subclass_slug:
            return entry
    return None


def validate_subclass_timing(character, class_json: dict) -> tuple[bool, str | None]:
    required_level = int(class_json.get('subclass_level') or getattr(character.character_class, 'subclass_level', 3) or 3)
    if character.level < required_level:
        return False, f'Subclass cannot be selected before level {required_level}.'
    return True, None


RECHARGE_MAP = {
    'short_rest': FeatureUsageState.RECHARGE_SHORT_REST,
    'long_rest': FeatureUsageState.RECHARGE_LONG_REST,
    'day': FeatureUsageState.RECHARGE_DAY,
}


def subclass_slug_for(name) -> str:
    return str(name or '').strip().lower().replace(' ', '-')


def validate_subclass_definition(definition: dict) -> tuple[bool, str | None]:
    if not isinstance(definition, dict):
        return False, 'Subclass definition must be an object.'

    if not str(definition.get('name') or '').strip():
        return False, 'Subclass definition requires a name.'

    features = definition.get('features')
    if not isinstance(features, dict) or not features:
        return False, 'Subclass definition requires features.'

    mechanics = definition.get('mechanics', {})
    if not isinstance(mechanics, dict):
        return False, 'Subclass mechanics must be an object.'

    resources = mechanics.get('resources', [])
    if not isinstance(resources, list):
        return False, 'Subclass mechanics.resources must be a list.'

    for resource in resources:
        if not isinstance(resource, dict) or not str(resource.get('key') or '').strip():
            return False, 'Each subclass resource requires a key.'
        max_uses = resource.get('maxUses')
        if isinstance(max_uses, bool) or not isinstance(max_uses, int) or max_uses < 0:
            return False, 'Subclass resource maxUses must be a non-negative integer.'
        recharge = str(resource.get('recharge') or '').strip()
        if recharge and recharge not in RECHARGE_MAP:
            return False, 'Subclass resource recharge is not supported.'

    return True, None


def backfill_subclass_resources(character, subclass_definition: dict) -> None:
    """Reconcile subclass-owned resources with the active subclass definition."""
    resources = ((subclass_definition or {}).get('mechanics') or {}).get('resources') or []
    active_keys = set()

    for resource in resources:
        if not isinstance(resource, dict):
            continue

        key = str(resource.get('key') or '').strip()
        if not key:
            continue

        max_uses = int(resource.get('maxUses') or 0)
        recharge_type = RECHARGE_MAP.get(str(resource.get('recharge') or '').strip(), FeatureUsageState.RECHARGE_CUSTOM)
        feature_key = f'subclass:{key}'
        active_keys.add(feature_key)

        state, created = FeatureUsageState.objects.get_or_create(
            character=character,
            feature_key=feature_key,
            defaults={
                'source_type': FeatureUsageState.SOURCE_SUBCLASS,
                'current_uses': max_uses,
                'recharge_type': recharge_type,
                'override_payload': {'max_uses': max_uses},
            },
        )
        if created:
            continue

        payload = dict(state.override_payload or {})
        payload['max_uses'] = max_uses
        state.override_payload = payload
        state.recharge_type = recharge_type
        state.current_uses = min(state.current_uses, max_uses)
        state.save(update_fields=['override_payload', 'recharge_type', 'current_uses'])

    FeatureUsageState.objects.filter(
        character=character,
        source_type=FeatureUsageState.SOURCE_SUBCLASS,
    ).exclude(feature_key__in=active_keys).delete()
