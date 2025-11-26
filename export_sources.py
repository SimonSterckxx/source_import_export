import yaml
from typing import List, Dict, Any
from auth import prompt_credentials, save_credentials
from vaultspeed_sdk.client import Client, UserPasswordAuthentication
from vaultspeed_sdk.project import Project, get_projects
from vaultspeed_sdk.source.source import Source, get_sources
from vaultspeed_sdk.source.release import get_source_releases
from vaultspeed_sdk.source.objects import get_source_objects, fetch_source_objects
from vaultspeed_sdk.source.object import get_objects

# Logging control - set to False to show only final summaries
VERBOSE = False

def log(msg):
    """Print intermediate progress messages only if VERBOSE is True"""
    if VERBOSE:
        print(msg)


def prompt_case_conversion():
    """Prompt user if they're changing OBJECT_NAMES_CASE_SENSITIVE parameter
    
    Returns:
        True if conversion needed, False otherwise
    """
    print("\n" + "="*60)
    print("PATTERN CASE CONVERSION")
    print("="*60)
    print("Are you changing the OBJECT_NAMES_CASE_SENSITIVE parameter")
    print("in the target environment?")
    print()
    
    while True:
        response = input("Changing OBJECT_NAMES_CASE_SENSITIVE? (yes/no) [no]: ").strip().lower()
        if response == '' or response == 'n' or response == 'no':
            return False
        elif response == 'y' or response == 'yes':
            print("Patterns will be automatically converted to opposite case")
            return True
        else:
            print("Invalid response. Please enter 'yes' or 'no'.")


def detect_pattern_case(patterns: List[str]) -> str:
    """Detect if patterns are predominantly uppercase or lowercase
    
    Args:
        patterns: List of pattern strings to analyze
    
    Returns:
        'upper' if predominantly uppercase, 'lower' if predominantly lowercase
    """
    if not patterns:
        return 'lower'  # Default to lower if no patterns
    
    uppercase_count = 0
    lowercase_count = 0
    
    for pattern in patterns:
        # Only count alphabetic characters
        alpha_chars = [c for c in pattern if c.isalpha()]
        if not alpha_chars:
            continue
            
        upper_in_pattern = sum(1 for c in alpha_chars if c.isupper())
        lower_in_pattern = sum(1 for c in alpha_chars if c.islower())
        
        if upper_in_pattern > lower_in_pattern:
            uppercase_count += 1
        elif lower_in_pattern > upper_in_pattern:
            lowercase_count += 1
    
    # Return the predominant case
    return 'upper' if uppercase_count > lowercase_count else 'lower'



def export_project_and_sources_to_yaml(project: Project, sources: List[Source], filename: str, include_project_parameters: bool = True, auto_convert_case: bool = False):
    """Export project metadata, parameters, and all source data to a single YAML file
    
    Args:
        project: The VaultSpeed project
        sources: List of sources to export
        filename: Output YAML filename
        include_project_parameters: If False, only exports project name/description (useful for single source exports)
        auto_convert_case: If True, automatically detect and convert pattern case to opposite
    """
    
    # If auto_convert_case is True, first collect all patterns to detect current case
    convert_pattern_case = None
    if auto_convert_case:
        log(f"  ⏳ Analyzing pattern case...")
        all_patterns = []
        for source in sources:
            try:
                # Collect object exclusion patterns
                for exclusion in source.object_exclusions:
                    all_patterns.append(exclusion.pattern)
            except:
                pass
            try:
                # Collect attribute exclusion patterns
                for exclusion in source.attribute_exclusions:
                    all_patterns.append(exclusion.pattern)
            except:
                pass
            try:
                # Collect name removal patterns
                for pattern in source.name_removal_patterns:
                    all_patterns.append(pattern.pattern)
            except:
                pass
        
        # Detect current case and set opposite
        if all_patterns:
            current_case = detect_pattern_case(all_patterns)
            convert_pattern_case = 'lower' if current_case == 'upper' else 'upper'
            case_from = "UPPERCASE" if current_case == 'upper' else "lowercase"
            case_to = "lowercase" if current_case == 'upper' else "UPPERCASE"
            log(f"  Detected {case_from} patterns, will convert to {case_to}")
        else:
            log(f"  No patterns found to convert")
    
    export_data = {
        'project': {
            'name': project.name,
            'description': project.description,
            'parameters': []
        },
        'sources': []
    }
    
    # Export project parameters (only if requested)
    total_project_params = 0
    changed_project_params = 0
    
    if include_project_parameters:
        log(f"  ⏳ Fetching project parameters...")
        try:
            parameters = project.parameters
            for param in parameters.values():
                is_changed = getattr(param, 'changed', False)
                
                param_data: Dict[str, Any] = {
                    'name': param.name,
                    'value': param.value,
                    'overwrite_lock': param.overwrite_lock,
                    'manual_flag': param.manual_flag,
                    'description': param.description,
                    'level': param.level.value if hasattr(param.level, 'value') else str(param.level),
                    'value_type': param.value_type,
                    'type': param.type,
                    'changed': is_changed
                }
                
                export_data['project']['parameters'].append(param_data)
                total_project_params += 1
                
                if is_changed or param.overwrite_lock:
                    changed_project_params += 1
                    
        except Exception as e:
            log(f"    ⚠️  Could not fetch project parameters: {e}")
        
        log(f"  ✓ Exported {total_project_params} project parameter(s) ({changed_project_params} modified)")
    else:
        log(f"  ℹ️  Skipping project parameters (single source export)")
    
    # Export sources
    if not sources:
        log("  ⚠️  No sources to export")
    else:
        log(f"\n  ⏳ Exporting {len(sources)} source(s)...")
    
    total_params = 0
    changed_params = 0
    total_obj_exclusions = 0
    total_attr_exclusions = 0
    total_name_patterns = 0
    total_releases = 0
    total_objects = 0
    total_signature_objects = 0
    total_hubs = 0
    total_object_splits = 0
    total_sat_splits = 0
    skipped_sources = 0
    
    for source in sources:
        log(f"  📦 Processing: {source.name}")
        try:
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
                'database_link': source.database_link.name if source.database_link else None,
                'parameters': [],
                'object_exclusions': [],
                'attribute_exclusions': [],
                'name_removal_patterns': [],
                'releases': [],
                'objects': [],
            }
        except Exception as e:
            log(f"    ❌ Failed to read source properties: {e}")
            log(f"    ⏭️  Skipping this source")
            skipped_sources += 1
            continue
        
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
            log(f"    ⚠️  Could not fetch parameters: {e}")
        
        # Export object exclusions
        try:
            exclusions = source.object_exclusions
            for exclusion in exclusions:
                pattern = exclusion.pattern
                # Convert case if requested
                if convert_pattern_case == 'upper':
                    pattern = pattern.upper()
                elif convert_pattern_case == 'lower':
                    pattern = pattern.lower()
                
                source_data['object_exclusions'].append({
                    'pattern': pattern,
                    'reason': exclusion.reason
                })
                total_obj_exclusions += 1
        except Exception as e:
            log(f"    ⚠️  Could not fetch object exclusions: {e}")
        
        # Export attribute exclusions
        try:
            exclusions = source.attribute_exclusions
            for exclusion in exclusions:
                pattern = exclusion.pattern
                # Convert case if requested
                if convert_pattern_case == 'upper':
                    pattern = pattern.upper()
                elif convert_pattern_case == 'lower':
                    pattern = pattern.lower()
                
                source_data['attribute_exclusions'].append({
                    'pattern': pattern,
                    'reason': exclusion.reason
                })
                total_attr_exclusions += 1
        except Exception as e:
            log(f"    ⚠️  Could not fetch attribute exclusions: {e}")
        
        # Export name removal patterns
        try:
            patterns = source.name_removal_patterns
            for pattern in patterns:
                pattern_str = pattern.pattern
                # Convert case if requested
                if convert_pattern_case == 'upper':
                    pattern_str = pattern_str.upper()
                elif convert_pattern_case == 'lower':
                    pattern_str = pattern_str.lower()
                
                source_data['name_removal_patterns'].append({
                    'pattern': pattern_str,
                    'reason': pattern.reason
                })
                total_name_patterns += 1
        except Exception as e:
            log(f"    ⚠️  Could not fetch name removal patterns: {e}")
        
        # Fetch and export source objects (trigger agent to get from source system)
        try:
            log(f"    ⏳ Fetching objects from source system...")
            fetch_source_objects(source._client, source.identifier)
            log(f"    ✓ Objects retrieved from source system")
            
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
            log(f"    ⚠️  Could not fetch objects: {e}")
            selected_object_names = []
        
        # Export only the last release
        try:
            releases = get_source_releases(source._client, source.identifier)
            if releases:
                # Get the last release (most recent)
                last_release = releases[-1]
                release_info = {
                    'number': last_release.number,
                    'comment': last_release.comment,
                    'date': last_release.date.isoformat() if last_release.date else None,
                    'saved': last_release.saved,
                    'locked': last_release.locked,
                    'hidden': last_release.hidden,
                    'selected_objects': selected_object_names.copy(),
                    'signature_objects': [],
                    'hubs': [],
                    'satellite_splits': [] 
                }
                
                # Export signature objects (SourceObjects with object_type)
                try:
                    log(f"    ⏳ Fetching signature objects from release {last_release.number}...")
                    
                    try:
                        signature_objects = last_release.objects
                    except (AttributeError, Exception):
                        log(f"    ℹ️  Trying alternative method to fetch objects...")
                        try:
                            signature_objects = get_objects(source._client, last_release.identifier)
                        except Exception as e2:
                            raise Exception(f"Could not fetch objects: {e2}")
                    
                    # Process the signature objects
                    for sig_obj in signature_objects:
                        # Export all objects (enabled and disabled)
                        obj_type_value = sig_obj.object_type.value if hasattr(sig_obj.object_type, 'value') else str(sig_obj.object_type)
                        cdc_type_value = sig_obj.cdc_type.value if hasattr(sig_obj.cdc_type, 'value') else str(sig_obj.cdc_type)
                        
                        obj_data = {
                            'name': sig_obj.name,
                            'full_name': sig_obj.name,  # Object name in source
                            'short_name': sig_obj.short_name,
                            'abbreviated_name': sig_obj.abbreviated_name,
                            'object_type': obj_type_value,  # Signature Object type (Hub and Satellite, etc.)
                            'cdc_type': cdc_type_value,  # CDC type
                            'comment': sig_obj.comment,
                            'multi_active': sig_obj.multi_active,
                            'enabled': sig_obj.enabled,  # Whether object is enabled
                            'ignored': not sig_obj.enabled,  # Whether object is ignored (inverse of enabled)
                            'disabled_reason': sig_obj.disabled_reason if hasattr(sig_obj, 'disabled_reason') else '',  # Ignore reason
                            'is_split': False,  # Track if this is a split object
                            'split_info': None,  # Will contain split details if this is a split
                            'attributes': [],  # Will contain attribute information with key properties
                            'relationships': []  # Will contain foreign key relationships
                        }
                        
                        # Export attributes with their key properties
                        try:
                            attributes = sig_obj.attributes
                            for attr in attributes:
                                attr_data = {
                                    'name': attr.name,
                                    'short_name': attr.short_name if hasattr(attr, 'short_name') else attr.name,
                                    'abbreviated_name': attr.abbreviated_name if hasattr(attr, 'abbreviated_name') else attr.name,
                                    'data_type': attr.data_type if hasattr(attr, 'data_type') else None,
                                    'data_length': attr.data_length if hasattr(attr, 'data_length') else None,
                                    'data_scale': attr.data_scale if hasattr(attr, 'data_scale') else None,
                                    'nullable': attr.nullable if hasattr(attr, 'nullable') else True,
                                    'primary_key': attr.primary_key if hasattr(attr, 'primary_key') else False,
                                    'business_key': attr.business_key if hasattr(attr, 'business_key') else False,
                                    'universal_identifier': attr.universal_identifier if hasattr(attr, 'universal_identifier') else False,
                                    'non_historic': attr.non_historic if hasattr(attr, 'non_historic') else False,
                                    'mass_storage': attr.mass_storage if hasattr(attr, 'mass_storage') else False,
                                    'unique_key': attr.unique_key if hasattr(attr, 'unique_key') else False,
                                    'subsequence_attribute': attr.subsequence_attribute if hasattr(attr, 'subsequence_attribute') else False,
                                    'modification_attribute': attr.modification_attribute if hasattr(attr, 'modification_attribute') else False,
                                    'unique_identifier': attr.unique_identifier if hasattr(attr, 'unique_identifier') else False,
                                    'selected': attr.selected if hasattr(attr, 'selected') else True
                                }
                                obj_data['attributes'].append(attr_data)
                        except Exception as attr_err:
                            log(f"      ⚠️  Could not fetch attributes for '{sig_obj.name}': {attr_err}")
                        
                        # Export relationships (foreign keys)
                        try:
                            relationships = sig_obj.relationships
                            for rel in relationships:
                                rel_data = {
                                    'name': rel.name,
                                    'ref_object_name': rel.ref_object_name,
                                    'ref_constraint_name': rel.ref_constraint_name,
                                    'enabled': rel.enabled,
                                    'driving_key': rel.driving_key,
                                    'attributes': []
                                }
                                # Export relationship attributes (the attribute pairs)
                                for rel_attr in rel.attributes:
                                    rel_data['attributes'].append({
                                        'from_attribute': rel_attr.attribute_name,
                                        'to_attribute': rel_attr.ref_attribute_name,
                                        'order': rel_attr.order
                                    })
                                obj_data['relationships'].append(rel_data)
                        except Exception as rel_err:
                            log(f"      ⚠️  Could not fetch relationships for '{sig_obj.name}': {rel_err}")
                        
                        # Check if this is a split object
                        if hasattr(sig_obj, '_split_id') and sig_obj._split_id and sig_obj._split_id != 'ORIGINAL':
                            obj_data['is_split'] = True
                            obj_data['split_info'] = {
                                'split_id': sig_obj._split_id,
                                'parent_table_name': None,  # Will need to find the parent
                                'auto_sync_constraints': sig_obj._auto_sync_constraints if hasattr(sig_obj, '_auto_sync_constraints') else False,
                                'auto_sync_referencing_constraints': sig_obj._auto_sync_referencing_constraints if hasattr(sig_obj, '_auto_sync_referencing_constraints') else False,
                                'auto_sync_attributes': sig_obj._auto_sync_attributes if hasattr(sig_obj, '_auto_sync_attributes') else False,
                                'deduplicate_data_on_load': sig_obj._deduplicate_data_on_load if hasattr(sig_obj, '_deduplicate_data_on_load') else False,
                                'filter_expression': sig_obj._filter_expression if hasattr(sig_obj, '_filter_expression') else ''
                            }
                            # Find parent object name
                            parent_obj = next((obj for obj in signature_objects if obj.identifier == sig_obj._parent_table_identifier), None)
                            if parent_obj:
                                obj_data['split_info']['parent_table_name'] = parent_obj.name
                        
                        release_info['signature_objects'].append(obj_data)
                    
                    # Count object splits
                    object_splits_count = sum(1 for obj in release_info['signature_objects'] if obj.get('is_split'))
                    
                    total_signature_objects += len(release_info['signature_objects'])
                    total_object_splits += object_splits_count
                    log(f"    ✓ Exported {len(release_info['signature_objects'])} signature object(s) ({object_splits_count} splits)")
                    
                except Exception as e:
                    error_msg = str(e)
                    log(f"    ⚠️  Could not fetch signature objects: {error_msg}")
                    log(f"    ℹ️  Continuing without signature objects for this release")
                
                # Export hub information (single/multi master)
                if last_release.saved or last_release.locked:
                    try:
                        log(f"    ⏳ Fetching hub information from release {last_release.number}...")
                        hubs = last_release.hubs
                        
                        for hub in hubs.values():
                            hub_type_value = hub.hub_type.value if hasattr(hub.hub_type, 'value') else str(hub.hub_type)
                            release_info['hubs'].append({
                                'name': hub.name,
                                'hub_type': hub_type_value
                            })
                        
                        total_hubs += len(release_info['hubs'])
                        log(f"    ✓ Exported {len(release_info['hubs'])} hub(s)")
                    except Exception as e:
                        error_msg = str(e)
                        log(f"    ⚠️  Could not fetch hubs: {error_msg}")
                        log(f"    ℹ️  This may happen if the Data Vault model is not available")
                
                # Export satellite splits
                if last_release.saved or last_release.locked:
                    try:
                        log(f"    ⏳ Fetching satellite splits from release {last_release.number}...")
                        satellites = last_release.sats
                        
                        for sat in satellites.values():
                            # Get splits for this satellite
                            try:
                                splits = sat.splits
                                if not splits:
                                    continue
                                
                                all_split_attrs = []
                                try:
                                    response = source._client.get(
                                        url=f"source/release/{sat._source_release_id}/sat/{sat._base_id}/split-attributes"
                                    )
                                    if response and response.status_code == 200:
                                        all_split_attrs = response.json()
                                except Exception as e:
                                    log(f"      ⚠️  Could not fetch split attributes for satellite {sat.name}: {e}")
                                
                                for split in splits.values():
                                    # Filter attributes for this specific split
                                    split_attrs = [attr for attr in all_split_attrs if attr.get('tab_src_dv_split_id') == split.identifier]
                                    split_attributes = [attr.get('column_name') for attr in split_attrs if attr.get('column_name')]
                                    
                                    release_info['satellite_splits'].append({
                                        'satellite_name': sat.name,
                                        'split_name': split.name,
                                        'split_attributes': split_attributes
                                    })
                            except Exception as split_err:
                                log(f"      ⚠️  Could not fetch splits for satellite {sat.name}: {split_err}")
                        
                        if release_info['satellite_splits']:
                            total_sat_splits += len(release_info['satellite_splits'])
                            log(f"    ✓ Exported {len(release_info['satellite_splits'])} satellite split(s)")
                    except Exception as e:
                        error_msg = str(e)
                        log(f"    ⚠️  Could not fetch satellites: {error_msg}")
                        log(f"    ℹ️  This may happen if the Data Vault model is not available")
                
                source_data['releases'].append(release_info)
                total_releases += 1
        except Exception as e:
            log(f"    ⚠️  Could not fetch releases: {e}")
        
        export_data['sources'].append(source_data)
    
    # Write to YAML file
    with open(filename, 'w', encoding='utf-8') as f:
        yaml.dump(export_data, f, default_flow_style=False, sort_keys=False, allow_unicode=True)
    
    print(f"\n✓ Exported to {filename}:")
    if include_project_parameters:
        print(f"  Project:")
        print(f"    - {total_project_params} parameter(s) ({changed_project_params} modified)")
    else:
        print(f"  Project: {project.name} (name and description only)")
    print(f"  Sources:")
    print(f"    - {len(sources)} source(s) ({skipped_sources} skipped)")
    print(f"    - {total_params} source parameters ({changed_params} changed)")
    print(f"    - {total_obj_exclusions} object exclusion pattern(s)")
    print(f"    - {total_attr_exclusions} attribute exclusion pattern(s)")
    print(f"    - {total_name_patterns} name removal pattern(s)")
    print(f"    - {total_releases} release(s)")
    print(f"    - {total_objects} object(s)")
    print(f"    - {total_signature_objects} signature object(s) with object types")
    print(f"    - {total_object_splits} object split(s)")
    print(f"    - {total_hubs} hub(s) with master types")
    print(f"    - {total_sat_splits} satellite split(s)")


def main():
    # Get credentials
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
    
    project_idx = int(input(f"\nSelect project (1-{len(projects)}): ").strip() or "0") - 1
    if project_idx < 0 or project_idx >= len(projects):
        print("Invalid project selection")
        return
    selected_project = projects[project_idx]
    
    print(f"\n⏳ Exporting project '{selected_project.name}'...")
    
    # Ask user about case conversion for patterns
    auto_convert_case = prompt_case_conversion()
    
    # Get sources for the selected project
    print(f"\n⏳ Fetching sources from project '{selected_project.name}'...")
    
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
                    from vaultspeed_sdk.source.source import Source
                    # Manually parse the source using SDK's internal function
                    from vaultspeed_sdk.source.source import _parse_source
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
    
    # Prepare file naming
    project_name_safe = selected_project.name.replace(' ', '_').replace('/', '_')
    yaml_filename = f"project_{project_name_safe}.yaml"
    
    # Export project and all source data to YAML
    print(f"\n⏳ Exporting project and sources to YAML...")
    export_project_and_sources_to_yaml(selected_project, sources, yaml_filename, auto_convert_case=auto_convert_case)
    
    print(f"\n{'='*60}")
    print("EXPORT SUMMARY")
    print(f"{'='*60}")
    print(f"Project: {selected_project.name}")
    print(f"Output File: {yaml_filename}")
    print(f"{'='*60}")


if __name__ == "__main__":
    main()

