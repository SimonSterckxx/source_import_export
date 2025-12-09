#!/usr/bin/env python3
"""
VaultSpeed Import/Export CLI
Main menu for exporting and importing VaultSpeed projects and sources
"""

import sys
from pathlib import Path
from typing import List
from src.vaultspeed_tools.auth import prompt_credentials, save_credentials
from vaultspeed_sdk.client import Client, UserPasswordAuthentication
from vaultspeed_sdk.project import Project, get_projects
from vaultspeed_sdk.source.source import Source, get_sources
from vaultspeed_sdk.system import System

# Import functions from refactored modules
from src.vaultspeed_tools.exporters.sources import export_project_and_sources_to_yaml
from src.vaultspeed_tools.importers.sources import import_project, import_sources


def clear_screen():
    """Clear the terminal screen"""
    print("\n" * 2)


def print_header(title: str):
    """Print a formatted header"""
    print("\n" + "=" * 60)
    print(title.center(60))
    print("=" * 60 + "\n")


def get_release_selection(sources: List[Source], client: Client) -> str:
    """Ask user which release(s) to export
    
    Args:
        sources: List of sources to check for releases
        client: VaultSpeed client
        
    Returns:
        str: 'last', 'all', or specific release number as string
    """
    from vaultspeed_sdk.source.release import get_source_releases
    
    # Get releases from first source to show available options
    if not sources:
        return 'last'
    
    try:
        first_source = sources[0]
        releases = get_source_releases(client, first_source.identifier)
        
        if not releases:
            print("\n⚠️  No releases found, will use default behavior")
            return 'last'
        
        print(f"\nAvailable releases in '{first_source.name}':")
        for release in releases:
            status = []
            if release.saved:
                status.append("saved")
            if release.locked:
                status.append("locked")
            if release.hidden:
                status.append("hidden")
            status_str = f" ({', '.join(status)})" if status else ""
            print(f"  {release.number}. {release.comment or 'No comment'}{status_str}")
        
        release_numbers = [r.number for r in releases]
        release_number_strs = {str(r.number): r.number for r in releases}
        min_release = min(release_numbers)
        max_release = max(release_numbers)
        
        print("\nRelease Selection Options:")
        print("  • Enter 'last' to export only the most recent release (default)")
        print("  • Enter 'all' to export all releases")
        print(f"  • Enter a release number (e.g., {min_release} to {max_release}) to export that release only")
        
        selection = input("\nWhich release(s) to export? [last]: ").strip()
        
        if not selection:
            return 'last'
        
        if selection.lower() in ['last', 'all']:
            return selection.lower()
        
        # Check if this release number exists
        if selection in release_number_strs:
            return selection
        else:
            print(f"⚠️  Release '{selection}' not found. Available: {', '.join(str(r) for r in release_numbers)}")
            print(f"⚠️  Using 'last' instead")
            return 'last'
            
    except Exception as e:
        print(f"⚠️  Could not fetch releases: {e}")
        print("  Using default 'last' release")
        return 'last'



def show_main_menu():
    """Display the main menu and return user choice"""
    print_header("VAULTSPEED IMPORT/EXPORT CLI")
    
    print("Main Menu:")
    print("  1. Export full project (project + all sources)")
    print("  2. Export single source")
    print("  3. Import from YAML file")
    print("  4. Exit")
    
    choice = input("\nSelect an option (1-4): ").strip()
    return choice


def export_full_project(client: Client):
    """Export a full project with all its sources"""
    print_header("EXPORT FULL PROJECT")
    
    # Get all projects
    try:
        projects = get_projects(client)
        print(f"Available Projects ({len(projects)}):")
        for i, project in enumerate(projects, 1):
            print(f"  {i}. {project.name}")
        
        if not projects:
            print("\n⚠️  No projects found")
            return
        
        # Select project
        project_idx = int(input(f"\nSelect project (1-{len(projects)}): ").strip() or "0") - 1
        if project_idx < 0 or project_idx >= len(projects):
            print("❌ Invalid project selection")
            return
        
        selected_project = projects[project_idx]
        
        print(f"\n⏳ Exporting project '{selected_project.name}'...")
        
        # Get sources for the selected project
        print(f"⏳ Fetching sources from project '{selected_project.name}'...")
        
        # Try bulk fetch first, if it fails due to None database links, fetch manually
        try:
            sources = get_sources(client, selected_project.identifier)
        except Exception as e:
            print(f"⚠️  Bulk fetch failed: {str(e)[:100]}...")
            
            # Fetch sources manually from API and filter out those with None database links
            print(f"⚠️  Attempting to fetch sources individually (skipping those without database links)...")
            try:
                # Use client.get_where to get sources for this project only
                response = client.get_where(url="sources", key="project_id", value=selected_project.identifier, check=False)
                raw_sources = response.json() if response else []
                
                sources = []
                skipped_count = 0
                for raw_src in raw_sources:
                    # Check if database_link_id is None
                    if raw_src.get('database_link_id') is None:
                        print(f"    ⏭️  Skipping '{raw_src.get('src_name', 'Unknown')}' (no database link)")
                        skipped_count += 1
                        continue
                    
                    # Try to create Source object for this source
                    try:
                        from vaultspeed_sdk.source.source import Source, _parse_source
                        source = _parse_source(client, raw_src)
                        sources.append(source)
                    except Exception as parse_error:
                        print(f"    ⚠️  Failed to parse '{raw_src.get('src_name', 'Unknown')}': {parse_error}")
                        skipped_count += 1
                
                if skipped_count > 0:
                    print(f"✓ Loaded {len(sources)} source(s), skipped {skipped_count} source(s) with issues")
                
            except Exception as manual_error:
                print(f"❌ Manual fetch also failed: {manual_error}")
                sources = []
        
        print(f"✓ Found {len(sources)} source(s)")
        
        # Ask which release(s) to export
        release_selection = get_release_selection(sources, client)
        print(f"✓ Will export release(s): {release_selection}")
        
        # Prepare file naming
        project_name_safe = selected_project.name.replace(' ', '_').replace('/', '_')
        yaml_filename = f"project_{project_name_safe}.yaml"
        
        # Export project and all source data to YAML
        print(f"\n⏳ Exporting project and sources to YAML...")
        export_project_and_sources_to_yaml(selected_project, sources, yaml_filename, release_selection=release_selection)
        
        print(f"\n{'='*60}")
        print("EXPORT COMPLETE")
        print(f"{'='*60}")
        print(f"Project: {selected_project.name}")
        print(f"Output File: {yaml_filename}")
        print(f"{'='*60}")
        
    except Exception as e:
        print(f"\n❌ Error during export: {e}")


def export_single_source(client: Client):
    """Export a single source"""
    print_header("EXPORT SINGLE SOURCE")
    
    try:
        # Get all projects
        projects = get_projects(client)
        print(f"Available Projects ({len(projects)}):")
        for i, project in enumerate(projects, 1):
            print(f"  {i}. {project.name}")
        
        if not projects:
            print("\n⚠️  No projects found")
            return
        
        # Select project
        project_idx = int(input(f"\nSelect project (1-{len(projects)}): ").strip() or "0") - 1
        if project_idx < 0 or project_idx >= len(projects):
            print("❌ Invalid project selection")
            return
        
        selected_project = projects[project_idx]
        
        # Get sources for the selected project
        print(f"\n⏳ Fetching sources from project '{selected_project.name}'...")
        
        try:
            sources = get_sources(client, selected_project.identifier)
        except Exception as e:
            print(f"⚠️  Bulk fetch failed: {str(e)[:100]}...")
            
            # Fetch sources manually
            print(f"⚠️  Attempting to fetch sources individually...")
            try:
                response = client.get_where(url="sources", key="project_id", value=selected_project.identifier, check=False)
                raw_sources = response.json() if response else []
                
                sources = []
                skipped_count = 0
                for raw_src in raw_sources:
                    if raw_src.get('database_link_id') is None:
                        print(f"    ⏭️  Skipping '{raw_src.get('src_name', 'Unknown')}' (no database link)")
                        skipped_count += 1
                        continue
                    
                    try:
                        from vaultspeed_sdk.source.source import Source, _parse_source
                        source = _parse_source(client, raw_src)
                        sources.append(source)
                    except Exception as parse_error:
                        print(f"    ⚠️  Failed to parse '{raw_src.get('src_name', 'Unknown')}': {parse_error}")
                        skipped_count += 1
                
                if skipped_count > 0:
                    print(f"✓ Loaded {len(sources)} source(s), skipped {skipped_count} source(s) with issues")
                
            except Exception as manual_error:
                print(f"❌ Manual fetch also failed: {manual_error}")
                sources = []
        
        if not sources:
            print("\n⚠️  No sources found in this project")
            return
        
        # Display sources
        print(f"\nAvailable Sources ({len(sources)}):")
        for i, source in enumerate(sources, 1):
            print(f"  {i}. {source.name}")
        
        # Select source
        source_idx = int(input(f"\nSelect source (1-{len(sources)}): ").strip() or "0") - 1
        if source_idx < 0 or source_idx >= len(sources):
            print("❌ Invalid source selection")
            return
        
        selected_source = sources[source_idx]
        
        # Ask which release(s) to export
        release_selection = get_release_selection([selected_source], client)
        print(f"✓ Will export release(s): {release_selection}")
        
        # Prepare file naming
        source_name_safe = selected_source.name.replace(' ', '_').replace('/', '_')
        yaml_filename = f"source_{source_name_safe}.yaml"
        
        # Export single source (without project parameters)
        print(f"\n⏳ Exporting source '{selected_source.name}' to YAML...")
        export_project_and_sources_to_yaml(selected_project, [selected_source], yaml_filename, include_project_parameters=False, release_selection=release_selection)
        
        print(f"\n{'='*60}")
        print("EXPORT COMPLETE")
        print(f"{'='*60}")
        print(f"Project: {selected_project.name}")
        print(f"Source: {selected_source.name}")
        print(f"Output File: {yaml_filename}")
        print(f"{'='*60}")
        
    except Exception as e:
        print(f"\n❌ Error during export: {e}")


def import_from_yaml(client: Client):
    """Import from a YAML file"""
    print_header("IMPORT FROM YAML")
    
    # Ask for YAML filename
    yaml_file = input("Enter YAML filename to import: ").strip()
    
    if not yaml_file:
        print("❌ No filename provided")
        return
    
    # Check if file exists
    if not Path(yaml_file).exists():
        print(f"❌ File not found: {yaml_file}")
        return
    
    try:
        import yaml
        
        # Read YAML file to determine what it contains
        print(f"\n⏳ Reading YAML file...")
        with open(yaml_file, 'r', encoding='utf-8') as f:
            yaml_data = yaml.safe_load(f)
        
        has_project = 'project' in yaml_data
        has_sources = 'sources' in yaml_data
        
        if not has_project and not has_sources:
            print("❌ Error: YAML file must contain 'project' and/or 'sources' sections")
            return
        
        print(f"✓ Found YAML with:")
        if has_project:
            project_data = yaml_data.get('project', {})
            print(f"  - Project: {project_data.get('name', 'Unknown')}")
            print(f"    - {len(project_data.get('parameters', []))} parameter(s)")
        if has_sources:
            sources_data = yaml_data.get('sources', [])
            print(f"  - {len(sources_data)} source(s)")
        
        # Import project if present
        target_project = None
        if has_project:
            print(f"\n{'=' * 60}")
            print("IMPORTING PROJECT")
            print(f"{'=' * 60}")
            target_project = import_project(client, yaml_file)
            
            if target_project is None:
                print("\n⚠️  Project import failed or was cancelled")
                if has_sources:
                    # Ask if user wants to continue with sources
                    response = input("\nContinue with source import? (yes/no) [no]: ").strip().lower()
                    if response != 'yes':
                        return
        
        # Import sources if present
        if has_sources:
            print(f"\n{'=' * 60}")
            print("IMPORTING SOURCES")
            print(f"{'=' * 60}")
            
            system = System(client)
            
            import_sources(client, yaml_file, target_project=target_project, system=system)
        
        print(f"\n{'='*60}")
        print("IMPORT COMPLETE")
        print(f"{'='*60}")
        
    except Exception as e:
        print(f"\n❌ Error during import: {e}")
        import traceback
        traceback.print_exc()


def main():
    """Main CLI entry point"""
    try:
        # Main loop: authenticate before each operation
        while True:
            # Step 1: Login using auth.py
            print_header("AUTHENTICATION")
            base_url, username, password, should_save, profile_name = prompt_credentials()
            
            # Initialize VaultSpeed SDK client
            print("\n🔄 Connecting to VaultSpeed...")
            auth = UserPasswordAuthentication(api_url=base_url, username=username, password=password)
            client = Client(base_url=base_url, auth=auth)
            print("✓ Connected successfully")
            
            if should_save:
                save_credentials(base_url, username, password, profile_name)
            
            # Show menu and perform action
            choice = show_main_menu()
            
            if choice == "1":
                export_full_project(client)
            
            elif choice == "2":
                export_single_source(client)
            
            elif choice == "3":
                import_from_yaml(client)
            
            elif choice == "4":
                print("\n👋 Goodbye!")
                sys.exit(0)
            
            else:
                print("\n❌ Invalid option. Please select 1-4.")
            
            # After operation completes, loop back to authentication
            print("\n" + "=" * 60)
            print("Returning to login screen...")
            print("=" * 60)
    
    except KeyboardInterrupt:
        print("\n\n⚠️  Interrupted by user")
        sys.exit(1)
    except Exception as e:
        print(f"\n❌ Fatal error: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()

