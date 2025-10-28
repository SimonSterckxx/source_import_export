#!/usr/bin/env python3
"""Export all database links from VaultSpeed to a YAML file"""

import yaml
from typing import List
from vaultspeed_sdk.client import Client, UserPasswordAuthentication
from vaultspeed_sdk.database_link import DatabaseLink, get_database_links
from auth import prompt_credentials, save_credentials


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


def main():
    # Get credentials using the same authentication flow
    base_url, username, password, should_save, profile_name = prompt_credentials()
    
    # Initialize VaultSpeed SDK client
    print("\n🔄 Connecting to VaultSpeed...")
    auth = UserPasswordAuthentication(api_url=base_url, username=username, password=password)
    client = Client(base_url=base_url, auth=auth)
    print("✓ Connected successfully")
    
    if should_save:
        save_credentials(base_url, username, password, profile_name)
    
    # Get all database links
    print(f"\n⏳ Fetching database links...")
    database_links = get_database_links(client)
    
    if not database_links:
        print("No database links found")
        return
    
    print(f"✓ Found {len(database_links)} database link(s)")
    
    # Export to YAML
    filename = "database_links.yaml"
    print(f"\n📝 Exporting database links...")
    export_database_links_to_yaml(database_links, filename)
    
    print("\n✅ Export complete!")


if __name__ == "__main__":
    main()

