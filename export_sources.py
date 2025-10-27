import yaml
from typing import List, Dict, Any
from auth import prompt_credentials, save_credentials
from vaultspeed_sdk.client import Client, UserPasswordAuthentication
from vaultspeed_sdk.project import Project, get_projects
from vaultspeed_sdk.source.source import Source, get_sources
from vaultspeed_sdk.source.release import get_source_releases
from vaultspeed_sdk.source.objects import get_source_objects, fetch_source_objects


def export_sources_to_yaml(sources: List[Source], project_name: str, filename: str):
    """Export all source data to a single YAML file"""
    if not sources:
        print("No sources to export")
        return
    
    export_data = {
        'project_name': project_name,
        'sources': []
    }
    
    total_params = 0
    changed_params = 0
    total_obj_exclusions = 0
    total_attr_exclusions = 0
    total_name_patterns = 0
    total_releases = 0
    total_objects = 0
    
    for source in sources:
        print(f"  📦 Processing: {source.name}")
        
        source_data: Dict[str, Any] = {
            'source_name': source.name,
            'short_name': source.short_name,
            'bk_name': source.bk_name,
            'record_name': source.record_name,
            'physical_schema': source.physical_schema,
            'cdc_type': source.cdc_type.value if hasattr(source.cdc_type, 'value') else str(source.cdc_type),
            'source_type': source.src_type.value if hasattr(source.src_type, 'value') else str(source.src_type),
            'database_type': source.database_type.value if hasattr(source.database_type, 'value') else str(source.database_type),
            'build_flag': source.build_flag,
            'database_link': source.database_link.name if source.database_link else '',
            'parameters': [],
            'object_exclusions': [],
            'attribute_exclusions': [],
            'name_removal_patterns': [],
            'releases': [],
            'objects': [],
        }
        
        # Export parameters
        try:
            parameters = source.parameters
            for param in parameters.values():
                is_changed = getattr(param, 'changed', False)
                source_data['parameters'].append({
                    'parameter_name': param.name if hasattr(param, 'name') else '',
                    'parameter_value': param.value if hasattr(param, 'value') else '',
                    'changed': is_changed
                })
                total_params += 1
                if is_changed:
                    changed_params += 1
        except Exception as e:
            print(f"    ⚠️  Could not fetch parameters: {e}")
        
        # Export object exclusions
        try:
            exclusions = source.object_exclusions
            for exclusion in exclusions:
                source_data['object_exclusions'].append({
                    'pattern': exclusion.pattern,
                    'reason': exclusion.reason
                })
                total_obj_exclusions += 1
        except Exception as e:
            print(f"    ⚠️  Could not fetch object exclusions: {e}")
        
        # Export attribute exclusions
        try:
            exclusions = source.attribute_exclusions
            for exclusion in exclusions:
                source_data['attribute_exclusions'].append({
                    'pattern': exclusion.pattern,
                    'reason': exclusion.reason
                })
                total_attr_exclusions += 1
        except Exception as e:
            print(f"    ⚠️  Could not fetch attribute exclusions: {e}")
        
        # Export name removal patterns
        try:
            patterns = source.name_removal_patterns
            for pattern in patterns:
                source_data['name_removal_patterns'].append({
                    'pattern': pattern.pattern,
                    'reason': pattern.reason
                })
                total_name_patterns += 1
        except Exception as e:
            print(f"    ⚠️  Could not fetch name removal patterns: {e}")
        
        # Fetch and export source objects (trigger agent to get from source system)
        try:
            print(f"    ⏳ Fetching objects from source system...")
            fetch_source_objects(source._client, source.identifier)
            print(f"    ✓ Objects retrieved from source system")
            
            # Now get the objects with their enabled/selected status
            objects = get_source_objects(source._client, source.identifier)
            selected_object_names = []
            for obj in objects:
                # Only export enabled/selected objects
                if obj.enabled:
                    source_data['objects'].append({
                        'name': obj.name,
                        'enabled': obj.enabled
                    })
                    selected_object_names.append(obj.name)
                    total_objects += 1
        except Exception as e:
            print(f"    ⚠️  Could not fetch objects: {e}")
            selected_object_names = []
        
        # Export releases
        try:
            releases = get_source_releases(source._client, source.identifier)
            for release in releases:
                release_info = {
                    'number': release.number,
                    'comment': release.comment,
                    'date': release.date.isoformat() if release.date else None,
                    'saved': release.saved,
                    'locked': release.locked,
                    'hidden': release.hidden,
                    'selected_objects': selected_object_names.copy()  # Use the enabled objects
                }
                
                source_data['releases'].append(release_info)
                total_releases += 1
        except Exception as e:
            print(f"    ⚠️  Could not fetch releases: {e}")
        
        export_data['sources'].append(source_data)
    
    # Write to YAML file
    with open(filename, 'w', encoding='utf-8') as f:
        yaml.dump(export_data, f, default_flow_style=False, sort_keys=False, allow_unicode=True)
    
    print(f"\n✓ Exported to {filename}:")
    print(f"  - {len(sources)} source(s)")
    print(f"  - {total_params} parameters ({changed_params} changed)")
    print(f"  - {total_obj_exclusions} object exclusion pattern(s)")
    print(f"  - {total_attr_exclusions} attribute exclusion pattern(s)")
    print(f"  - {total_name_patterns} name removal pattern(s)")
    print(f"  - {total_releases} release(s)")
    print(f"  - {total_objects} object(s)")


def main():
    # Get credentials using the same authentication flow as import_signatures.py
    base_url, username, password, should_save, profile_name = prompt_credentials()
    
    # Initialize VaultSpeed SDK client
    print("\n🔄 Connecting to VaultSpeed...")
    auth = UserPasswordAuthentication(api_url=base_url, username=username, password=password)
    client = Client(base_url=base_url, auth=auth)
    print("✓ Connected successfully")
    
    if should_save:
        save_credentials(base_url, username, password, profile_name)
    
    # Get all projects using SDK
    projects = get_projects(client)
    print(f"\nProjects ({len(projects)}):")
    for i, project in enumerate(projects, 1):
        print(f"  {i}. {project.name}")
    if not projects:
        print("No projects found")
        return
    
    project_idx = int(input(f"\nSelect project (1-{len(projects)}): ")) - 1
    selected_project = projects[project_idx]
    
    print(f"\n⏳ Fetching sources from project '{selected_project.name}'...")
    
    # Get sources for the selected project
    sources = get_sources(client, selected_project.identifier)
    
    if not sources:
        print(f"No sources found in project '{selected_project.name}'")
        return
    
    print(f"✓ Found {len(sources)} source(s)")
    
    # Prepare file naming
    project_name_safe = selected_project.name.replace(' ', '_')
    yaml_filename = f"sources_{project_name_safe}.yaml"
    
    # Export all source data to YAML
    print(f"\n⏳ Exporting all source data to YAML...")
    export_sources_to_yaml(sources, selected_project.name, yaml_filename)
    
    print(f"\n{'='*60}")
    print("EXPORT SUMMARY")
    print(f"{'='*60}")
    print(f"Project: {selected_project.name}")
    print(f"Output File: {yaml_filename}")
    print(f"{'='*60}")


if __name__ == "__main__":
    main()

