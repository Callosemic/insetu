"""Shared gather_bp blueprint and schemas for insetu.core.gather."""

from insetu.core.sdk import InSetuExtension

VFS_INDEX_SCHEMA = {
    'manifest_ledger': {
        'filepath': 'TEXT PRIMARY KEY',
        'entry_json': 'TEXT',
        'timestamp': 'REAL'
    },
    'sync_metadata': {
        'key': 'TEXT PRIMARY KEY',
        'value': 'TEXT'
    },
    'affinity_edges': {
        'edge_id': 'TEXT PRIMARY KEY',
        'file_a': 'TEXT NOT NULL',
        'file_b': 'TEXT NOT NULL',
        'commit_co_count': 'REAL DEFAULT 0.0',
        'pin_co_count': 'REAL DEFAULT 0.0',
        'chat_co_count': 'REAL DEFAULT 0.0',
        'scout_miss_count': 'REAL DEFAULT 0.0',
        'last_updated_at': 'REAL NOT NULL'
    }
}

GATHER_SETTINGS_SCHEMA = [
    {
        "id": "max_context_size_kb", "label": "Max Context Size (KB)", "type": "number", "scope": "workspace", "default": 0,
        "description": "Set to 0 to use the default 250 KB chunk limit. Context files exceeding this limit will be cleanly split into numbered parts."
    },
    {
        "id": "domain_colors", "label": "Domain Intent Colors", "type": "intent_map", "scope": "workspace",
        "default": {"primary": ["core", "workspace"], "success": [], "warning": ["quickpack"], "danger": [], "highlight": ["doc"], "neutral": []},
        "description": "Map semantic intent colors to arrays of title keywords.",
        "intent_legend": ["primary", "success", "warning", "danger", "highlight", "neutral"]
    }
]

gather_bp = InSetuExtension(
    'gather', __name__, core=True, settings_schema=GATHER_SETTINGS_SCHEMA, extra_schemas={'vfs_index': VFS_INDEX_SCHEMA},
    volumes={'contexts': {'tier': 'cache', 'scheme': 'ctx', 'path_key': 'contexts_dir', 'legacy_dirs': ['ext/gather/data/contexts', 'cache/contexts']}},
)
