#!/usr/bin/env python3
"""Export all database links from VaultSpeed to a YAML file"""

import yaml
from typing import List
from vaultspeed_sdk.database_link import DatabaseLink


def export_database_links_to_yaml(database_links: List[DatabaseLink], filename: str):
    """Export all database links to a YAML file"""
    if not database_links:
        print("No database links to export")
        return
    
    export_data = {
        'database_links': []
    }
    
    for db_link in database_links:
        print(f"  🔗 Processing: {db_link.name}")
        
        db_link_data = {
            'name': db_link.name,
            'link_type': db_link.link_type.value if hasattr(db_link.link_type, 'value') else str(db_link.link_type),
            'database_type': db_link.database_type.value if hasattr(db_link.database_type, 'value') else str(db_link.database_type),
            'url': db_link.url
        }
        export_data['database_links'].append(db_link_data)
    
    # Write to YAML file
    with open(filename, 'w', encoding='utf-8') as f:
        yaml.dump(export_data, f, default_flow_style=False, sort_keys=False, allow_unicode=True)
    
    print(f"\n✓ Exported to {filename}:")
    print(f"  - {len(database_links)} database link(s)")


