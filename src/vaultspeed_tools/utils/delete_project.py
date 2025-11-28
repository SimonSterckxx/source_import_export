#!/usr/bin/env python3
"""Delete a project from VaultSpeed"""

from vaultspeed_sdk.client import Client
from vaultspeed_sdk.project import Project, delete_project


def delete_project_interactive(client: Client, project: Project):
    """Interactively delete a project after confirmation
    
    Args:
        client: VaultSpeed client
        project: Project to delete
    """
    # Show project details
    print(f"\n{'=' * 60}")
    print("PROJECT DETAILS")
    print(f"{'=' * 60}")
    print(f"Name: {project.name}")
    print(f"Description: {project.description}")
    print(f"ID: {project.identifier}")
    print(f"{'=' * 60}")
    
    # Confirm deletion
    print(f"\n⚠️  WARNING: You are about to permanently delete project '{project.name}'")
    print("⚠️  This action CANNOT be undone!")
    
    confirmation = input(f"\nType the project name '{project.name}' to confirm deletion: ").strip()
    
    if confirmation != project.name:
        print("\n❌ Project name does not match. Deletion cancelled.")
        return False
    
    # Final confirmation
    final_confirm = input("\nAre you absolutely sure? (yes/no): ").strip().lower()
    
    if final_confirm != 'yes':
        print("\n❌ Deletion cancelled.")
        return False
    
    # Delete the project
    print(f"\n🗑️  Deleting project '{project.name}'...")
    try:
        delete_project(client, project)
        print(f"✓ Project '{project.name}' has been deleted successfully")
        
        print(f"\n{'=' * 60}")
        print("DELETION SUMMARY")
        print(f"{'=' * 60}")
        print(f"Deleted Project: {project.name}")
        print(f"Project ID: {project.identifier}")
        print(f"{'=' * 60}")
        return True
        
    except Exception as e:
        print(f"\n❌ Failed to delete project: {e}")
        return False


