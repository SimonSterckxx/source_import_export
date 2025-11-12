#!/usr/bin/env python3
"""
Test script for VaultSpeed source release creation.
Login, select a project and source, then create a test release.
"""

from auth import prompt_credentials, save_credentials
from vaultspeed_sdk.client import Client, UserPasswordAuthentication
from vaultspeed_sdk.project import Project, get_projects
from vaultspeed_sdk.source.source import Source, get_sources
from vaultspeed_sdk.source.release import (
    ReleaseParts, 
    create_source_release, 
    get_source_releases
)


def select_project(client: Client) -> Project:
    """Let user select a project from available projects"""
    print("\n" + "=" * 60)
    print("SELECT PROJECT")
    print("=" * 60)
    
    projects = get_projects(client)
    
    if not projects:
        print("❌ No projects found")
        return None
    
    print(f"\nAvailable Projects ({len(projects)}):")
    for i, project in enumerate(projects, 1):
        print(f"  {i}. {project.name}")
        if project.description:
            print(f"     Description: {project.description}")
    
    while True:
        try:
            choice = input(f"\nSelect project (1-{len(projects)}): ").strip()
            project_idx = int(choice) - 1
            
            if 0 <= project_idx < len(projects):
                selected_project = projects[project_idx]
                print(f"✓ Selected project: {selected_project.name}")
                return selected_project
            else:
                print("❌ Invalid selection. Please try again.")
        except ValueError:
            print("❌ Invalid input. Please enter a number.")
        except KeyboardInterrupt:
            print("\n\n❌ Cancelled by user")
            return None


def select_source(client: Client, project: Project) -> Source:
    """Let user select a source from the project"""
    print("\n" + "=" * 60)
    print("SELECT SOURCE")
    print("=" * 60)
    
    print(f"\n⏳ Fetching sources from project '{project.name}'...")
    
    try:
        sources = get_sources(client, project.identifier)
    except Exception as e:
        print(f"❌ Failed to fetch sources: {e}")
        return None
    
    if not sources:
        print("❌ No sources found in this project")
        return None
    
    print(f"\nAvailable Sources ({len(sources)}):")
    for i, source in enumerate(sources, 1):
        db_link = source.database_link.name if source.database_link else "No DB Link"
        print(f"  {i}. {source.name}")
        print(f"     Short Name: {source.short_name}")
        print(f"     Database Link: {db_link}")
        print(f"     Build Flag: {source.build_flag}")
    
    while True:
        try:
            choice = input(f"\nSelect source (1-{len(sources)}): ").strip()
            source_idx = int(choice) - 1
            
            if 0 <= source_idx < len(sources):
                selected_source = sources[source_idx]
                print(f"✓ Selected source: {selected_source.name}")
                return selected_source
            else:
                print("❌ Invalid selection. Please try again.")
        except ValueError:
            print("❌ Invalid input. Please enter a number.")
        except KeyboardInterrupt:
            print("\n\n❌ Cancelled by user")
            return None


def display_source_info(source: Source):
    """Display detailed information about the selected source"""
    print("\n" + "=" * 60)
    print("SOURCE INFORMATION")
    print("=" * 60)
    
    print(f"Name: {source.name}")
    print(f"Short Name: {source.short_name}")
    print(f"BK Name: {source.bk_name}")
    print(f"Record Name: {source.record_name}")
    print(f"Physical Schema: {source.physical_schema}")
    print(f"CDC Type: {source.cdc_type.value if hasattr(source.cdc_type, 'value') else source.cdc_type}")
    print(f"Source Type: {source.src_type.value if hasattr(source.src_type, 'value') else source.src_type}")
    print(f"Database Type: {source.database_type.value if hasattr(source.database_type, 'value') else source.database_type}")
    print(f"Build Flag: {source.build_flag}")
    
    if source.database_link:
        print(f"Database Link: {source.database_link.name}")
    else:
        print(f"Database Link: None (File-based source)")
    
    print("=" * 60)


def display_existing_releases(client: Client, source: Source):
    """Display existing releases for the source"""
    print("\n⏳ Fetching existing releases...")
    
    try:
        releases = get_source_releases(client, source.identifier)
        
        if not releases:
            print("ℹ️  No existing releases found")
            return []
        
        print(f"\nExisting Releases ({len(releases)}):")
        for release in releases:
            status = []
            if release.saved:
                status.append("Saved")
            if release.locked:
                status.append("Locked")
            if release.hidden:
                status.append("Hidden")
            
            status_str = ", ".join(status) if status else "Active"
            
            print(f"  • Release {release.number}")
            print(f"    Comment: {release.comment or 'No comment'}")
            print(f"    Date: {release.date.strftime('%Y-%m-%d %H:%M:%S') if release.date else 'N/A'}")
            print(f"    Status: {status_str}")
        
        return releases
    except Exception as e:
        print(f"⚠️  Could not fetch releases: {e}")
        return []


def create_test_release(client: Client, source: Source, existing_releases: list):
    """Create a test release for the source"""
    print("\n" + "=" * 60)
    print("CREATE TEST RELEASE")
    print("=" * 60)
    
    # Suggest next release number
    if existing_releases:
        max_release = max(float(rel.number) for rel in existing_releases)
        suggested_number = max_release + 1.0
    else:
        suggested_number = 1.0
    
    print(f"\nSuggested release number: {suggested_number}")
    
    # Get release number from user
    while True:
        release_input = input(f"Enter release number [{suggested_number}]: ").strip()
        
        if not release_input:
            release_number = suggested_number
            break
        
        try:
            release_number = float(release_input)
            
            # Check if release already exists
            if any(float(rel.number) == release_number for rel in existing_releases):
                print(f"⚠️  Release {release_number} already exists. Please choose a different number.")
                continue
            
            break
        except ValueError:
            print("❌ Invalid input. Please enter a valid number.")
    
    # Get release comment
    default_comment = f"Test release created via source_test.py"
    comment_input = input(f"Enter release comment [{default_comment}]: ").strip()
    release_comment = comment_input if comment_input else default_comment
    
    # Create the release
    print(f"\n⏳ Creating release {release_number}...")
    
    try:
        create_source_release(
            client=client,
            src_id=source.identifier,
            release_number=release_number,
            release_comment=release_comment,
            keep=ReleaseParts.NOTHING,
            import_src_mtd=False
        )
        
        print(f"✓ Release {release_number} created successfully!")
        
        # Display summary
        print("\n" + "=" * 60)
        print("RELEASE SUMMARY")
        print("=" * 60)
        print(f"Source: {source.name}")
        print(f"Release Number: {release_number}")
        print(f"Comment: {release_comment}")
        print("=" * 60)
        
        return True
    except Exception as e:
        print(f"❌ Failed to create release: {e}")
        return False


def main():
    """Main function"""
    print("=" * 60)
    print("VAULTSPEED SOURCE RELEASE TEST")
    print("=" * 60)
    print("This script will guide you through:")
    print("  1. Login to VaultSpeed")
    print("  2. Select a project")
    print("  3. Select a source")
    print("  4. Create a test release")
    print("=" * 60)
    
    # Step 1: Login
    print("\n[STEP 1/4] LOGIN")
    base_url, username, password, should_save, profile_name = prompt_credentials()
    
    print("\n🔄 Connecting to VaultSpeed...")
    try:
        auth = UserPasswordAuthentication(api_url=base_url, username=username, password=password)
        client = Client(base_url=base_url, auth=auth)
        print("✓ Connected successfully")
    except Exception as e:
        print(f"❌ Failed to connect: {e}")
        return
    
    if should_save:
        save_credentials(base_url, username, password, profile_name)
    
    # Step 2: Select project
    print("\n[STEP 2/4] SELECT PROJECT")
    project = select_project(client)
    if not project:
        print("\n❌ No project selected. Exiting.")
        return
    
    # Step 3: Select source
    print("\n[STEP 3/4] SELECT SOURCE")
    source = select_source(client, project)
    if not source:
        print("\n❌ No source selected. Exiting.")
        return
    
    # Display source information
    display_source_info(source)
    
    # Display existing releases
    existing_releases = display_existing_releases(client, source)
    
    # Step 4: Create test release
    print("\n[STEP 4/4] CREATE TEST RELEASE")
    proceed = input("\nProceed with creating a test release? [Y/n]: ").strip().lower()
    
    if proceed == "" or proceed == "y":
        success = create_test_release(client, source, existing_releases)
        
        if success:
            print("\n✅ Test completed successfully!")
        else:
            print("\n⚠️  Test completed with errors")
    else:
        print("\n❌ Release creation cancelled by user")
    
    print("\n" + "=" * 60)
    print("TEST SESSION ENDED")
    print("=" * 60)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n\n❌ Interrupted by user")
    except Exception as e:
        print(f"\n❌ Unexpected error: {e}")
        import traceback
        traceback.print_exc()

