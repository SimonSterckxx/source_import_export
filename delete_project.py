#!/usr/bin/env python3
"""Delete a project from VaultSpeed"""

from auth import prompt_credentials, save_credentials
from vaultspeed_sdk.client import Client, UserPasswordAuthentication
from vaultspeed_sdk.project import Project, get_projects, delete_project


def main():
    print("=" * 60)
    print("DELETE PROJECT")
    print("=" * 60)
    print("⚠️  WARNING: This will permanently delete the selected project")
    print("=" * 60)
    
    # Get credentials
    base_url, username, password, should_save, profile_name = prompt_credentials()
    
    # Initialize VaultSpeed SDK client
    print("\n🔄 Connecting to VaultSpeed...")
    auth = UserPasswordAuthentication(api_url=base_url, username=username, password=password)
    client = Client(base_url=base_url, auth=auth)
    print("✓ Connected successfully")
    
    if should_save:
        save_credentials(base_url, username, password, profile_name)
    
    # Get all projects
    projects = get_projects(client)
    
    if not projects:
        print("\n❌ No projects found")
        return
    
    print(f"\nProjects ({len(projects)}):")
    for i, project in enumerate(projects, 1):
        print(f"  {i}. {project.name}")
    
    # Get project selection
    try:
        project_idx = int(input(f"\nSelect project to delete (1-{len(projects)}): ").strip()) - 1
        if project_idx < 0 or project_idx >= len(projects):
            print("❌ Invalid project selection")
            return
    except (ValueError, IndexError):
        print("❌ Invalid input")
        return
    
    selected_project = projects[project_idx]
    
    # Show project details
    print(f"\n{'=' * 60}")
    print("PROJECT DETAILS")
    print(f"{'=' * 60}")
    print(f"Name: {selected_project.name}")
    print(f"Description: {selected_project.description}")
    print(f"ID: {selected_project.identifier}")
    print(f"{'=' * 60}")
    
    # Confirm deletion
    print(f"\n⚠️  WARNING: You are about to permanently delete project '{selected_project.name}'")
    print("⚠️  This action CANNOT be undone!")
    
    confirmation = input(f"\nType the project name '{selected_project.name}' to confirm deletion: ").strip()
    
    if confirmation != selected_project.name:
        print("\n❌ Project name does not match. Deletion cancelled.")
        return
    
    # Final confirmation
    final_confirm = input("\nAre you absolutely sure? (yes/no): ").strip().lower()
    
    if final_confirm != 'yes':
        print("\n❌ Deletion cancelled.")
        return
    
    # Delete the project
    print(f"\n🗑️  Deleting project '{selected_project.name}'...")
    try:
        delete_project(client, selected_project)
        print(f"✓ Project '{selected_project.name}' has been deleted successfully")
        
        print(f"\n{'=' * 60}")
        print("DELETION SUMMARY")
        print(f"{'=' * 60}")
        print(f"Deleted Project: {selected_project.name}")
        print(f"Project ID: {selected_project.identifier}")
        print(f"{'=' * 60}")
        
    except Exception as e:
        print(f"\n❌ Failed to delete project: {e}")


if __name__ == "__main__":
    main()

