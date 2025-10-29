import yaml
import csv
from typing import Dict, List, Tuple, Any
from auth import prompt_credentials, save_credentials
from vaultspeed_sdk.client import Client, UserPasswordAuthentication
from vaultspeed_sdk.project import Project, get_projects, create_project
from vaultspeed_sdk.source.source import Source, get_sources
from vaultspeed_sdk.database_link import DatabaseLink, get_database_links
from vaultspeed_sdk.models.metadata.cdc_type import CdcTypes
from vaultspeed_sdk.models.metadata.source_type import SourceTypes
from vaultspeed_sdk.models.metadata.database_type import DatabaseTypes
from vaultspeed_sdk.source.release import ReleaseParts, create_source_release, get_source_releases
from vaultspeed_sdk.source.objects import get_source_objects, fetch_source_objects


def read_project_yaml(filename: str) -> Dict[str, Any]:
    """Read project from YAML file"""
    with open(filename, 'r', encoding='utf-8') as f:
        data = yaml.safe_load(f)
    return data


def apply_parameters_to_project(project: Project, parameters: List[Dict]) -> Tuple[int, int, int]:
    """Apply parameters to a project with multiple passes to handle dependencies
    
    Returns:
        Tuple of (applied, skipped, unchanged) counts
    """
    applied = 0
    skipped = 0
    unchanged = 0
    max_passes = 5  # Maximum number of passes to try
    
    try:
        # Get project parameters
        project_params = project.parameters
        
        # Track which parameters still need to be set
        pending_params = []
        for param_data in parameters:
            param_name = param_data['name']
            
            # Skip if parameter doesn't exist in project
            if param_name not in project_params:
                print(f"    ⚠️  Parameter '{param_name}' not found in project")
                skipped += 1
                continue
            
            # Check if parameter value is different from current value
            param = project_params[param_name]
            param_value = str(param_data['value']) if param_data['value'] is not None else ''
            current_value = str(param.value) if hasattr(param, 'value') and param.value is not None else ''
            overwrite_lock = param_data.get('overwrite_lock', False)
            
            # Only add to pending if the value is different or overwrite_lock status differs
            if current_value != param_value or param.overwrite_lock != overwrite_lock:
                pending_params.append(param_data)
            else:
                unchanged += 1
        
        # Make multiple passes to handle parameter dependencies
        for pass_num in range(1, max_passes + 1):
            if not pending_params:
                break
                
            still_pending = []
            applied_this_pass = 0
            
            for param_data in pending_params:
                param_name = param_data['name']
                param_value = str(param_data['value']) if param_data['value'] is not None else ''
                overwrite_lock = param_data.get('overwrite_lock', False)
                param = project_params[param_name]
                
                try:
                    # Apply the value if overwrite_lock is True in the YAML
                    if overwrite_lock:
                        param.value = param_value
                    else:
                        # Reset to default (remove override)
                        if param.overwrite_lock:
                            param.reset_value()
                    
                    applied += 1
                    applied_this_pass += 1
                except Exception as e:
                    # If it failed, add to still_pending for next pass
                    error_msg = str(e)
                    if "not available" in error_msg or "cannot be changed" in error_msg:
                        # This is a dependency issue, might work in next pass
                        still_pending.append(param_data)
                    else:
                        # Other error, log it and skip permanently
                        print(f"    ⚠️  Could not set parameter '{param_name}': {e}")
                        skipped += 1
            
            # Save parameters after each pass
            if applied_this_pass > 0:
                project_params.save()
                # Refresh parameters for next pass
                project_params = project.parameters
            
            # Update pending list for next pass
            pending_params = still_pending
            
            # If we made no progress this pass, no point continuing
            if applied_this_pass == 0 and still_pending:
                break
        
        # Any remaining pending parameters are truly skipped
        for param_data in pending_params:
            param_name = param_data['name']
            param_value = str(param_data['value']) if param_data['value'] is not None else ''
            param = project_params[param_name]
            
            try:
                param.value = param_value
                applied += 1
            except Exception as e:
                print(f"    ⚠️  Could not set parameter '{param_name}': {e}")
                skipped += 1
        
        # Final save
        if pending_params and applied > 0:
            project_params.save()
    
    except Exception as e:
        print(f"    ⚠️  Error applying parameters: {e}")
    
    return applied, skipped, unchanged


def read_sources_yaml(filename: str) -> Dict[str, Any]:
    """Read sources from YAML file"""
    with open(filename, 'r', encoding='utf-8') as f:
        data = yaml.safe_load(f)
    return data


def parse_enum(enum_class, value: str):
    """Parse enum value from string"""
    if not value:
        return None
    
    try:
        # Try direct value match
        for enum_member in enum_class:
            if enum_member.value == value or enum_member.name == value:
                return enum_member
        
        # Try uppercase name match
        return enum_class[value.upper()]
    except (KeyError, AttributeError):
        print(f"  ⚠️  Warning: Could not parse enum value '{value}' for {enum_class.__name__}")
        return None


def create_source_from_data(client: Client, project: Project, source_data: Dict, 
                           db_link_map: Dict[str, DatabaseLink]) -> Source:
    """Create a source from YAML data"""
    
    # Parse enums
    cdc_type = parse_enum(CdcTypes, source_data['cdc_type'])
    src_type = parse_enum(SourceTypes, source_data['source_type'])
    database_type = parse_enum(DatabaseTypes, source_data['database_type'])
    
    # Get database link (optional for file-based sources)
    db_link_name = source_data.get('database_link')
    db_link = None
    
    if db_link_name:
        db_link = db_link_map.get(db_link_name)
        if not db_link:
            raise ValueError(f"Database link '{db_link_name}' not found")
    else:
        print(f"    ℹ️  No database link (file-based source)")
    
    if not cdc_type:
        raise ValueError(f"Invalid CDC type: {source_data['cdc_type']}")
    
    if not src_type:
        raise ValueError(f"Invalid source type: {source_data['source_type']}")
    
    if not database_type:
        raise ValueError(f"Invalid database type: {source_data['database_type']}")
    
    # Create source (database_link can be None for file-based sources)
    source = project.create_source(
        name=source_data['source_name'],
        short_name=source_data['short_name'],
        bk_name=source_data['bk_name'],
        record_name=source_data['record_name'],
        physical_schema=source_data['physical_schema'],
        cdc_type=cdc_type,
        database_link=db_link,
        src_type=src_type,
        database_type=database_type
    )
    
    # Set build_flag
    build_flag = source_data.get('build_flag', True)
    if isinstance(build_flag, str):
        source.build_flag = build_flag.lower() != 'false'
    else:
        source.build_flag = bool(build_flag)
    
    return source


def apply_parameters_to_source(source: Source, parameters: List[Dict]) -> Tuple[int, int, int, List[Dict]]:
    """Apply parameters to a source with multiple passes to handle dependencies
    
    Returns:
        Tuple of (applied, skipped, unchanged, skipped_details)
        skipped_details is a list of dicts with parameter details that were skipped
    """
    applied = 0
    skipped = 0
    unchanged = 0
    skipped_details = []  # Track details of skipped parameters
    max_passes = 5  # Maximum number of passes to try
    
    try:
        # Get source parameters
        source_params = source.parameters
        
        # Track which parameters still need to be set
        pending_params = []
        for param_data in parameters:
            param_name = param_data['parameter_name']
            
            # Skip if parameter doesn't exist in source
            if param_name not in source_params:
                skipped += 1
                skipped_details.append({
                    'source_name': source.name,
                    'parameter_name': param_name,
                    'parameter_value': param_data['parameter_value'],
                    'error': 'Parameter does not exist in source'
                })
                continue
            
            # Check if parameter value is different from current value
            param = source_params[param_name]
            param_value = str(param_data['parameter_value']) if param_data['parameter_value'] is not None else ''
            current_value = str(param.value) if hasattr(param, 'value') and param.value is not None else ''
            
            # Only add to pending if the value is different
            if current_value != param_value:
                pending_params.append(param_data)
            else:
                unchanged += 1
        
        # Make multiple passes to handle parameter dependencies
        for pass_num in range(1, max_passes + 1):
            if not pending_params:
                break
                
            still_pending = []
            applied_this_pass = 0
            
            for param_data in pending_params:
                param_name = param_data['parameter_name']
                param_value = str(param_data['parameter_value']) if param_data['parameter_value'] is not None else ''
                param = source_params[param_name]
                
                try:
                    # Set the value
                    param.value = param_value
                    applied += 1
                    applied_this_pass += 1
                except Exception as e:
                    # If it failed, add to still_pending for next pass
                    error_msg = str(e)
                    if "not available" in error_msg or "cannot be changed" in error_msg:
                        # This is a dependency issue, might work in next pass
                        still_pending.append(param_data)
                    else:
                        # Other error, log it and skip permanently
                        print(f"    ⚠️  Could not set parameter '{param_name}': {e}")
                        skipped += 1
                        skipped_details.append({
                            'source_name': source.name,
                            'parameter_name': param_name,
                            'parameter_value': param_value,
                            'error': error_msg
                        })
            
            # Save parameters after each pass
            if applied_this_pass > 0:
                source_params.save()
                # Refresh parameters for next pass
                source_params = source.parameters
            
            # Update pending list for next pass
            pending_params = still_pending
            
            # If we made no progress this pass, no point continuing
            if applied_this_pass == 0 and still_pending:
                break
        
        # Any remaining pending parameters are truly skipped
        for param_data in pending_params:
            param_name = param_data['parameter_name']
            param_value = str(param_data['parameter_value']) if param_data['parameter_value'] is not None else ''
            param = source_params[param_name]
            
            try:
                param.value = param_value
                applied += 1
            except Exception as e:
                print(f"    ⚠️  Could not set parameter '{param_name}': {e}")
                skipped += 1
                skipped_details.append({
                    'source_name': source.name,
                    'parameter_name': param_name,
                    'parameter_value': param_value,
                    'error': str(e)
                })
        
        # Final save
        if pending_params and applied > 0:
            source_params.save()
    
    except Exception as e:
        print(f"    ⚠️  Error applying parameters: {e}")
    
    return applied, skipped, unchanged, skipped_details


def save_skipped_parameters_to_csv(skipped_params: List[Dict], filename: str):
    """Save skipped parameters to CSV file for manual review"""
    if not skipped_params:
        print(f"\n✓ No skipped parameters - all applicable parameters were set successfully!")
        return
    
    fieldnames = ['source_name', 'parameter_name', 'parameter_value', 'error']
    
    with open(filename, 'w', encoding='utf-8', newline='') as csvfile:
        writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
        writer.writeheader()
        
        for param in skipped_params:
            writer.writerow(param)
    
    print(f"\n📄 Skipped parameters saved to: {filename}")
    print(f"   Review this file to see which parameters need manual attention.")


def apply_exclusions_to_source(source: Source, exclusions: List[Dict]) -> int:
    """Apply object exclusions to a source"""
    applied = 0
    for exclusion in exclusions:
        try:
            source.exclude_object(
                pattern=exclusion['pattern'],
                reason=exclusion.get('reason', '')
            )
            applied += 1
        except Exception as e:
            print(f"      ⚠️  Could not add object exclusion '{exclusion['pattern']}': {e}")
    return applied


def apply_attribute_exclusions_to_source(source: Source, exclusions: List[Dict]) -> int:
    """Apply attribute exclusions to a source"""
    applied = 0
    for exclusion in exclusions:
        try:
            source.exclude_attribute(
                pattern=exclusion['pattern'],
                reason=exclusion.get('reason', '')
            )
            applied += 1
        except Exception as e:
            print(f"      ⚠️  Could not add attribute exclusion '{exclusion['pattern']}': {e}")
    return applied


def apply_name_removal_patterns_to_source(source: Source, patterns: List[Dict]) -> int:
    """Apply name removal patterns to a source"""
    applied = 0
    for pattern in patterns:
        try:
            source.remove_name_pattern(
                pattern=pattern['pattern'],
                reason=pattern.get('reason', '')
            )
            applied += 1
        except Exception as e:
            print(f"      ⚠️  Could not add name removal pattern '{pattern['pattern']}': {e}")
    return applied


def create_releases_for_source(source: Source, releases: List[Dict], skip_existing: bool = True) -> Tuple[int, int]:
    """Create releases for a source
    
    Note: Objects should already be selected on the source before calling this function.
    The release will use whatever objects are currently enabled.
    
    Returns:
        Tuple of (created, skipped) counts
    """
    created = 0
    skipped = 0
    
    if not releases:
        return created, skipped
    
    # Get existing releases
    try:
        existing_releases = get_source_releases(source._client, source.identifier)
        existing_release_numbers = {rel.number for rel in existing_releases}
    except Exception:
        existing_release_numbers = set()
    
    for release_data in releases:
        release_number = release_data['number']
        
        # Check if release already exists
        if release_number in existing_release_numbers:
            if skip_existing:
                skipped += 1
                continue
            else:
                print(f"      ⚠️  Release {release_number} already exists, skipping")
                skipped += 1
                continue
        
        try:
            create_source_release(
                client=source._client,
                src_id=source.identifier,
                release_number=float(release_number),
                release_comment=release_data.get('comment', ''),
                keep=ReleaseParts.NOTHING,
                import_src_mtd=False
            )
            created += 1
        except Exception as e:
            print(f"      ⚠️  Could not create release {release_number}: {e}")
            skipped += 1
    
    return created, skipped


def fetch_and_compare_objects(source: Source, expected_objects: List[Dict]) -> Tuple[int, int, int, int]:
    """Fetch objects from source system via agent and compare with YAML data
    
    Uses case-insensitive matching for object names.
    
    Returns:
        Tuple of (matched, new_objects, missing_objects, status_changes) counts
    """
    matched = 0
    new_objects = 0
    missing_objects = 0
    status_changes = 0
    
    try:
        # Trigger agent to fetch objects from source system and get them
        print(f"    ⏳ Fetching objects from source system via agent...")
        fetched_objects = source.get_source_objects(refresh=True)  # refresh=True fetches from agent
        print(f"    ✓ Objects retrieved from source system")
        
        # Create a map of fetched objects (case-insensitive keys)
        fetched_objects_map = {obj.name.lower(): obj for obj in fetched_objects}
        
        # Create a map of expected objects (case-insensitive keys)
        expected_objects_map = {obj['name'].lower(): obj for obj in expected_objects}
        
        # Filter to only objects that should be selected (from YAML)
        objects_to_select = []
        for obj_name_lower in expected_objects_map:
            if obj_name_lower in fetched_objects_map:
                objects_to_select.append(fetched_objects_map[obj_name_lower])
                matched += 1
            else:
                # Object in YAML but not in source system
                missing_objects += 1
        
        # Check for new objects (in source system but not in YAML)
        for obj_name_lower in fetched_objects_map:
            if obj_name_lower not in expected_objects_map:
                new_objects += 1
        
        # Select only the objects that were in the YAML (the enabled ones from export)
        if objects_to_select:
            print(f"    ⏳ Selecting {len(objects_to_select)} source object(s)...")
            source.select_source_objects(objects=objects_to_select, selected=True)
            print(f"    ✓ Selected {len(objects_to_select)} object(s)")
        else:
            print(f"    ⚠️  No matching objects to select")
                
    except Exception as e:
        print(f"      ⚠️  Error fetching/comparing objects: {e}")
    
    return matched, new_objects, missing_objects, status_changes


def import_project(client: Client, yaml_file: str) -> Project:
    """Import project from YAML file
    
    Returns:
        The target project that was created or selected
    """
    # Read YAML file
    print(f"\n⏳ Reading YAML file...")
    try:
        yaml_data = read_project_yaml(yaml_file)
        project_data = yaml_data.get('project', {})
        project_name = project_data.get('name', 'Unknown')
        project_description = project_data.get('description', '')
        parameters_data = project_data.get('parameters', [])
        
        print(f"✓ Found project '{project_name}'")
        print(f"  - Description: {project_description}")
        print(f"  - {len(parameters_data)} parameter(s)")
    except FileNotFoundError as e:
        print(f"❌ Error: {e}")
        return None
    except Exception as e:
        print(f"❌ Error reading YAML file: {e}")
        return None
    
    # Get all projects
    projects = get_projects(client)
    print(f"\nExisting Projects ({len(projects)}):")
    for i, project in enumerate(projects, 1):
        print(f"  {i}. {project.name}")
    
    # Ask user whether to create new or update existing
    print(f"\nOptions:")
    print(f"  1. Create new project with name '{project_name}'")
    print(f"  2. Update an existing project's parameters")
    
    choice = input(f"\nSelect option (1 or 2): ").strip()
    
    target_project = None
    action = None
    
    if choice == "1":
        # Create new project
        print(f"\n🔨 Creating new project '{project_name}'...")
        try:
            target_project = create_project(
                client=client,
                name=project_name,
                description=project_description
            )
            print(f"    ✓ Project created (ID: {target_project.identifier})")
            action = "created"
        except Exception as e:
            print(f"    ❌ Failed to create project: {e}")
            return None
    
    elif choice == "2":
        # Update existing project
        if not projects:
            print("No projects found to update")
            return None
        
        project_idx = int(input(f"\nSelect target project to update (1-{len(projects)}): ").strip()) - 1
        if project_idx < 0 or project_idx >= len(projects):
            print("Invalid project selection")
            return None
        
        target_project = projects[project_idx]
        print(f"\n📝 Updating project '{target_project.name}'...")
        
        # Optionally update name and description
        update_metadata = input(f"Update project name and description? (yes/no) [no]: ").strip().lower()
        if update_metadata == 'yes':
            try:
                target_project.name = project_name
                target_project.description = project_description
                print(f"    ✓ Updated project metadata")
            except Exception as e:
                print(f"    ⚠️  Could not update project metadata: {e}")
        
        action = "updated"
    else:
        print("Invalid choice")
        return None
    
    # Apply parameters
    applied = 0
    skipped = 0
    unchanged = 0
    if parameters_data:
        print(f"\n⏳ Applying parameters to project '{target_project.name}'...")
        applied, skipped, unchanged = apply_parameters_to_project(target_project, parameters_data)
        print(f"    ✓ Applied {applied} parameter(s), {unchanged} unchanged, {skipped} skipped")
    
    # Summary
    print(f"\n{'=' * 60}")
    print("IMPORT SUMMARY")
    print(f"{'=' * 60}")
    print(f"Action: Project {action}")
    print(f"Project: {target_project.name}")
    if parameters_data:
        print(f"Parameters:")
        print(f"  - Applied: {applied}")
        print(f"  - Unchanged: {unchanged}")
        print(f"  - Skipped: {skipped}")
    print(f"{'=' * 60}")
    
    return target_project


def import_sources(client: Client, yaml_file: str, target_project: Project = None):
    """Import sources from YAML file
    
    Args:
        client: VaultSpeed client
        yaml_file: Path to YAML file
        target_project: Optional pre-selected target project (from import_project)
    """
    # Read YAML file
    try:
        yaml_data = read_sources_yaml(yaml_file)
        sources_data = yaml_data.get('sources', [])
        
        # Try to get project name from the new structure first, fallback to old structure
        if 'project' in yaml_data and isinstance(yaml_data['project'], dict):
            project_name = yaml_data['project'].get('name', 'Unknown')
        else:
            project_name = yaml_data.get('project_name', 'Unknown')
        
        total_params = sum(len(src.get('parameters', [])) for src in sources_data)
        total_obj_exclusions = sum(len(src.get('object_exclusions', [])) for src in sources_data)
        total_attr_exclusions = sum(len(src.get('attribute_exclusions', [])) for src in sources_data)
        total_name_patterns = sum(len(src.get('name_removal_patterns', [])) for src in sources_data)
        total_releases = sum(len(src.get('releases', [])) for src in sources_data)
        
        if not sources_data:
            print("⚠️  No sources found in YAML file")
            return
            
        print(f"✓ Found {len(sources_data)} source(s) from project '{project_name}'")
        print(f"  - {total_params} parameter(s)")
        print(f"  - {total_obj_exclusions} object exclusion(s)")
        print(f"  - {total_attr_exclusions} attribute exclusion(s)")
        print(f"  - {total_name_patterns} name removal pattern(s)")
        print(f"  - {total_releases} release(s)")
    except Exception as e:
        print(f"❌ Error reading sources from YAML: {e}")
        return
    
    # If no target project provided, ask user to select one
    if target_project is None:
        # Get all projects
        projects = get_projects(client)
        print(f"\nTarget Projects ({len(projects)}):")
        for i, project in enumerate(projects, 1):
            print(f"  {i}. {project.name}")
        if not projects:
            print("No projects found")
            return
        
        project_idx = int(input(f"\nSelect target project (1-{len(projects)}): ")) - 1
        target_project = projects[project_idx]
    else:
        print(f"\n✓ Using target project: {target_project.name}")
    
    # Get existing sources in target project to check for duplicates
    print(f"\n⏳ Checking existing sources in '{target_project.name}'...")
    try:
        existing_sources = get_sources(client, target_project.identifier)
        existing_source_names = {src.name for src in existing_sources}
    except Exception:
        # No sources exist in the project yet
        existing_sources = []
        existing_source_names = set()
    
    # Get database links
    print(f"\n⏳ Loading database links...")
    db_links = get_database_links(client)
    db_link_map = {link.name: link for link in db_links}
    print(f"✓ Found {len(db_links)} database link(s)")
    
    # Ask user about duplicate handling
    duplicates = [src for src in sources_data if src['source_name'] in existing_source_names]
    if duplicates:
        print(f"\n⚠️  Warning: {len(duplicates)} source(s) already exist in target project:")
        for dup in duplicates[:5]:  # Show first 5
            print(f"    - {dup['source_name']}")
        if len(duplicates) > 5:
            print(f"    ... and {len(duplicates) - 5} more")
        
        response = input("\nSkip existing sources? (yes/no) [yes]: ").strip().lower()
        skip_existing = response == '' or response == 'yes'
    else:
        skip_existing = True
    
    # Create sources
    print(f"\n{'=' * 60}")
    print("CREATING SOURCES")
    print(f"{'=' * 60}")
    
    created_count = 0
    skipped_count = 0
    failed_count = 0
    total_params_applied = 0
    total_obj_exclusions_applied = 0
    total_attr_exclusions_applied = 0
    total_name_patterns_applied = 0
    total_releases_created = 0
    total_releases_skipped = 0
    total_objects_matched = 0
    total_objects_new = 0
    total_objects_missing = 0
    total_objects_status_changed = 0
    all_skipped_params = []  # Collect all skipped parameters
    
    for source_data in sources_data:
        source_name = source_data['source_name']
        
        # Check if source already exists
        if source_name in existing_source_names:
            if skip_existing:
                print(f"\n⏭️  Skipping '{source_name}' (already exists)")
                skipped_count += 1
                continue
            else:
                print(f"\n⚠️  '{source_name}' already exists - attempting to update parameters and patterns")
                try:
                    # Find existing source
                    existing_source = next(src for src in existing_sources if src.name == source_name)
                    
                    # Apply parameters
                    if source_data.get('parameters'):
                        applied, skipped_params, unchanged, skipped_details = apply_parameters_to_source(
                            existing_source, 
                            source_data['parameters']
                        )
                        total_params_applied += applied
                        all_skipped_params.extend(skipped_details)
                        print(f"    ✓ Updated {applied} parameter(s), {unchanged} unchanged, {skipped_params} skipped")
                    
                    # Apply exclusions and patterns
                    if source_data.get('object_exclusions'):
                        applied = apply_exclusions_to_source(existing_source, source_data['object_exclusions'])
                        total_obj_exclusions_applied += applied
                        print(f"    ✓ Applied {applied} object exclusion(s)")
                    
                    if source_data.get('attribute_exclusions'):
                        applied = apply_attribute_exclusions_to_source(existing_source, source_data['attribute_exclusions'])
                        total_attr_exclusions_applied += applied
                        print(f"    ✓ Applied {applied} attribute exclusion(s)")
                    
                    if source_data.get('name_removal_patterns'):
                        applied = apply_name_removal_patterns_to_source(existing_source, source_data['name_removal_patterns'])
                        total_name_patterns_applied += applied
                        print(f"    ✓ Applied {applied} name removal pattern(s)")
                    
                    # Fetch and compare objects (before creating releases)
                    if source_data.get('objects'):
                        matched, new, missing, changed = fetch_and_compare_objects(existing_source, source_data['objects'])
                        total_objects_matched += matched
                        total_objects_new += new
                        total_objects_missing += missing
                        total_objects_status_changed += changed
                        print(f"    ✓ Objects: {matched} matched, {new} new, {missing} missing, {changed} status changed")
                    
                    # Apply releases (after objects are fetched)
                    if source_data.get('releases'):
                        print(f"    ⏳ Creating releases...")
                        created, skipped_rels = create_releases_for_source(existing_source, source_data['releases'], skip_existing=True)
                        total_releases_created += created
                        total_releases_skipped += skipped_rels
                        print(f"    ✓ Created {created} release(s), {skipped_rels} skipped")
                    
                    skipped_count += 1
                    continue
                except Exception as e:
                    print(f"    ❌ Failed to update: {e}")
                    failed_count += 1
                    continue
        
        # Create new source
        print(f"\n🔨 Creating source: {source_name}")
        try:
            source = create_source_from_data(client, target_project, source_data, db_link_map)
            print(f"    ✓ Source created (ID: {source.identifier})")
            created_count += 1
            
            # Apply parameters
            if source_data.get('parameters'):
                print(f"    ⏳ Applying parameters...")
                applied, skipped_params, unchanged, skipped_details = apply_parameters_to_source(
                    source, 
                    source_data['parameters']
                )
                total_params_applied += applied
                all_skipped_params.extend(skipped_details)
                print(f"    ✓ Applied {applied} parameter(s), {unchanged} unchanged, {skipped_params} skipped")
            
            # Apply object exclusions
            if source_data.get('object_exclusions'):
                print(f"    ⏳ Applying object exclusions...")
                applied = apply_exclusions_to_source(source, source_data['object_exclusions'])
                total_obj_exclusions_applied += applied
                print(f"    ✓ Applied {applied} object exclusion(s)")
            
            # Apply attribute exclusions
            if source_data.get('attribute_exclusions'):
                print(f"    ⏳ Applying attribute exclusions...")
                applied = apply_attribute_exclusions_to_source(source, source_data['attribute_exclusions'])
                total_attr_exclusions_applied += applied
                print(f"    ✓ Applied {applied} attribute exclusion(s)")
            
            # Apply name removal patterns
            if source_data.get('name_removal_patterns'):
                print(f"    ⏳ Applying name removal patterns...")
                applied = apply_name_removal_patterns_to_source(source, source_data['name_removal_patterns'])
                total_name_patterns_applied += applied
                print(f"    ✓ Applied {applied} name removal pattern(s)")
            
            # Fetch and compare objects (before creating releases)
            if source_data.get('objects'):
                matched, new, missing, changed = fetch_and_compare_objects(source, source_data['objects'])
                total_objects_matched += matched
                total_objects_new += new
                total_objects_missing += missing
                total_objects_status_changed += changed
                print(f"    ✓ Objects: {matched} matched, {new} new, {missing} missing, {changed} status changed")
            
            # Create releases (after objects are fetched)
            if source_data.get('releases'):
                print(f"    ⏳ Creating releases...")
                created, skipped_rels = create_releases_for_source(source, source_data['releases'], skip_existing=True)
                total_releases_created += created
                total_releases_skipped += skipped_rels
                print(f"    ✓ Created {created} release(s), {skipped_rels} skipped")
            
        except Exception as e:
            print(f"    ❌ Failed to create source: {e}")
            failed_count += 1
            continue
    
    # Save skipped parameters to CSV
    if all_skipped_params:
        skipped_filename = f"skipped_parameters_{target_project.name.replace(' ', '_')}.csv"
        save_skipped_parameters_to_csv(all_skipped_params, skipped_filename)
    
    # Summary
    print(f"\n{'=' * 60}")
    print("IMPORT SUMMARY")
    print(f"{'=' * 60}")
    print(f"Target Project: {target_project.name}")
    print(f"Sources:")
    print(f"  - Created: {created_count}")
    print(f"  - Skipped: {skipped_count}")
    print(f"  - Failed: {failed_count}")
    print(f"Parameters:")
    print(f"  - Applied: {total_params_applied}")
    print(f"  - Skipped: {len(all_skipped_params)}")
    print(f"Patterns:")
    print(f"  - Object Exclusions: {total_obj_exclusions_applied}")
    print(f"  - Attribute Exclusions: {total_attr_exclusions_applied}")
    print(f"  - Name Removal Patterns: {total_name_patterns_applied}")
    print(f"Releases:")
    print(f"  - Created: {total_releases_created}")
    print(f"  - Skipped: {total_releases_skipped}")
    print(f"Objects:")
    print(f"  - Matched: {total_objects_matched}")
    print(f"  - New (in source system): {total_objects_new}")
    print(f"  - Missing (not in source system): {total_objects_missing}")
    print(f"  - Status Changed: {total_objects_status_changed}")
    print(f"{'=' * 60}")


def main():
    print("=" * 60)
    print("IMPORT PROJECT AND SOURCES FROM YAML")
    print("=" * 60)
    
    # Get YAML filename
    yaml_file = input("\nEnter YAML filename to import: ").strip()
    if not yaml_file:
        print("No filename provided")
        return
    
    # Get credentials
    base_url, username, password, should_save, profile_name = prompt_credentials()
    
    # Initialize VaultSpeed SDK client
    print("\n🔄 Connecting to VaultSpeed...")
    auth = UserPasswordAuthentication(api_url=base_url, username=username, password=password)
    client = Client(base_url=base_url, auth=auth)
    print("✓ Connected successfully")
    
    if should_save:
        save_credentials(base_url, username, password, profile_name)
    
    # Read YAML file
    print(f"\n⏳ Reading YAML file...")
    try:
        yaml_data = read_sources_yaml(yaml_file)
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
            
    except FileNotFoundError as e:
        print(f"❌ Error: {e}")
        return
    except Exception as e:
        print(f"❌ Error reading YAML file: {e}")
        return
    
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
                print("⚠️  Skipping source import")
            return
    
    # Import sources if present
    if has_sources:
        print(f"\n{'=' * 60}")
        print("IMPORTING SOURCES")
        print(f"{'=' * 60}")
        import_sources(client, yaml_file, target_project=target_project)


if __name__ == "__main__":
    main()
