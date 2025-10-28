#!/usr/bin/env python3
"""Import database links from YAML to VaultSpeed"""

import yaml
from typing import Dict, Any
from vaultspeed_sdk.client import Client, UserPasswordAuthentication
from vaultspeed_sdk.database_link import (
    DatabaseLink,
    DatabaseLinkTypes,
    get_database_links,
    get_database_link,
    create_database_link
)
from vaultspeed_sdk.models.metadata.database_type import DatabaseTypes
from auth import prompt_credentials, save_credentials


def create_database_link_from_data(client: Client, db_link_data: Dict[str, Any]) -> bool:
    """Create a database link from YAML data"""
    name = db_link_data['name']
    
    try:
        # Check if database link already exists
        existing_db_link = get_database_link(client, name, check=False)
        if existing_db_link:
            print(f"    ⏭️  Already exists")
            return False
        
        # Parse link type
        link_type_str = db_link_data['link_type']
        link_type = DatabaseLinkTypes(link_type_str)
        
        # Parse database type
        database_type_str = db_link_data['database_type']
        database_type = DatabaseTypes(database_type_str)
        
        # Get URL (optional for AGENT type)
        url = db_link_data.get('url')
        
        # Create database link
        create_database_link(
            client=client,
            name=name,
            link_type=link_type,
            database_type=database_type,
            url=url
        )
        
        print(f"    ✓ Created successfully")
        return True
        
    except Exception as e:
        print(f"    ❌ Failed to create: {e}")
        return False


def import_database_links_from_yaml(client: Client, filename: str):
    """Import database links from YAML file"""
    # Read YAML file
    with open(filename, 'r', encoding='utf-8') as f:
        data = yaml.safe_load(f)
    
    database_links_data = data.get('database_links', [])
    
    if not database_links_data:
        print("No database links found in YAML file")
        return
    
    print(f"📖 Read {len(database_links_data)} database link(s) from {filename}")
    
    # Track statistics
    created = 0
    skipped = 0
    failed = 0
    
    print("\n" + "="*60)
    print("CREATING DATABASE LINKS")
    print("="*60 + "\n")
    
    for db_link_data in database_links_data:
        name = db_link_data.get('name', 'Unknown')
        print(f"🔗 Creating database link: {name}")
        
        result = create_database_link_from_data(client, db_link_data)
        
        if result is True:
            created += 1
        elif result is False:
            skipped += 1
        else:
            failed += 1
    
    # Print summary
    print("\n" + "="*60)
    print("IMPORT SUMMARY")
    print("="*60)
    print(f"Database Links:")
    print(f"  - Created: {created}")
    print(f"  - Skipped: {skipped}")
    print(f"  - Failed: {failed}")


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
    
    # Import from YAML
    filename = input("\nEnter YAML filename to import (default: database_links.yaml): ").strip() or "database_links.yaml"
    
    print(f"\n📥 Importing database links from {filename}...")
    import_database_links_from_yaml(client, filename)
    
    print("\n✅ Import complete!")


if __name__ == "__main__":
    main()

