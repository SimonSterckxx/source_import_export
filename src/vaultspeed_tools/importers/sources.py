import yaml
import csv
import re
from contextlib import contextmanager
from typing import Dict, List, Tuple, Any

from vaultspeed_sdk.client import Client
from vaultspeed_sdk.project import Project, get_projects, create_project
from vaultspeed_sdk.source.source import Source, get_sources
from vaultspeed_sdk.database_link import DatabaseLink, get_database_links
from vaultspeed_sdk.models.metadata.cdc_type import CdcTypes
from vaultspeed_sdk.models.metadata.source_type import SourceTypes
from vaultspeed_sdk.models.metadata.database_type import DatabaseTypes
from vaultspeed_sdk.models.metadata.object_type import SourceObjectTypes
from vaultspeed_sdk.models.metadata.hub_type import HubTypes
from vaultspeed_sdk.source.release import ReleaseParts, create_source_release, get_source_releases
from vaultspeed_sdk.source.objects import get_source_objects, fetch_source_objects
from vaultspeed_sdk.source.object import get_object
from vaultspeed_sdk.system import System
# Logging control - set to False to show only final summaries
VERBOSE = True

def log(msg):
    """Print intermediate progress messages only if VERBOSE is True"""
    if VERBOSE:
        print(msg)


def _url_is_project_source_create(url: str) -> bool:
    """SDK posts to ``project/{id}/source`` (relative URL, no leading slash)."""
    if not url:
        return False
    u = url if isinstance(url, str) else str(url)
    u = u.rstrip("/")
    return bool(re.search(r"(?:^|/)project/[^/]+/source$", u, re.IGNORECASE))


def _json_is_sdk_source_create_body(body: dict) -> bool:
    """Payload shape from ``vaultspeed_sdk.source.source.create_source``."""
    if not isinstance(body, dict):
        return False
    keys = body.keys()
    return (
        "src_name" in keys
        and "project_id" in keys
        and "src_type_id" in keys
        and "database_type_id" in keys
    )


def _url_is_source_record(url: str) -> bool:
    """SDK patches ``source/{src_id}`` (e.g. ``build_flag``) relative to API root."""
    if not url:
        return False
    u = url if isinstance(url, str) else str(url)
    u = u.rstrip("/")
    return bool(re.search(r"(?:^|/)source/[^/]+$", u, re.IGNORECASE))


def _json_is_sdk_source_patch_body(body: dict) -> bool:
    """Payload from ``Source._update_property`` (PATCH), which omits ``domain_id``."""
    if not isinstance(body, dict):
        return False
    keys = body.keys()
    return (
        "src_name" in keys
        and "cdc_id" in keys
        and "build_flag" in keys
        and "database_link_id" in keys
    )


@contextmanager
def _ensure_domain_id_on_source_create(client: Client, domain_id: Any = None):
    """API requires ``domain_id`` on source POST/PATCH bodies; SDK omits it. Patch ``Client.request``.

    Covers ``POST project/{{id}}/source`` (create) and ``PATCH source/{{id}}`` (e.g. ``build_flag``).
    ``domain_id`` should match export YAML; omit or null when not used.
    """
    orig_request = client.request

    def request_with_domain_id(url, method, params=None, data=None, files=None, timeout=None, json_input=None, headers=None):
        if not isinstance(json_input, dict):
            return orig_request(
                url,
                method,
                params=params,
                data=data,
                files=files,
                timeout=timeout,
                json_input=json_input,
                headers=headers,
            )
        if "domain_id" in json_input or "domainId" in json_input:
            return orig_request(
                url,
                method,
                params=params,
                data=data,
                files=files,
                timeout=timeout,
                json_input=json_input,
                headers=headers,
            )

        m = str(method).upper() if method else ""
        u = url if isinstance(url, str) else str(url)
        inject = False
        if m == "POST" and (_url_is_project_source_create(u) or _json_is_sdk_source_create_body(json_input)):
            inject = True
        elif m == "PATCH" and (_url_is_source_record(u) or _json_is_sdk_source_patch_body(json_input)):
            inject = True

        if inject:
            json_input = {**json_input, "domain_id": domain_id}

        return orig_request(
            url,
            method,
            params=params,
            data=data,
            files=files,
            timeout=timeout,
            json_input=json_input,
            headers=headers,
        )

    client.request = request_with_domain_id  # type: ignore[method-assign]
    try:
        yield
    finally:
        client.request = orig_request  # type: ignore[method-assign]


def get_object_names_case_sensitive(system: System) -> str:
    """Get the OBJECT_NAMES_CASE_SENSITIVE parameter value
    
    Args:
        system: The VaultSpeed system
    
    Returns:
        'UPPER', 'LOWER', or 'EXACT' based on the parameter value. Returns 'EXACT' if not found.
    """
    try:
        parameters = system.parameters
        for param in parameters:
            log(param.name)
            if param.name == 'OBJECT_NAMES_CASE_SENSITIVE':
                log(param.value)
                return str(param.value).upper()
    except Exception as e:
        log(f"    ⚠️  Could not read OBJECT_NAMES_CASE_SENSITIVE parameter: {e}")    
    return 'EXACT'

def convert_pattern_case(pattern: str, case_mode: str) -> str:
    """Convert pattern to the appropriate case based on OBJECT_NAMES_CASE_SENSITIVE setting
    
    Args:
        pattern: The pattern string to convert
        case_mode: 'UPPER', 'LOWER', or 'EXACT'
    
    Returns:
        Converted pattern string
    """
    if case_mode == 'UPPER':
        return pattern.upper()
    elif case_mode == 'LOWER':
        return pattern.lower()
    else:  # EXACT
        return pattern


def convert_patterns_in_list(patterns: List[Dict], case_mode: str) -> List[Dict]:
    """Convert all patterns in a list to the appropriate case
    
    Args:
        patterns: List of pattern dictionaries with 'pattern' key
        case_mode: 'UPPER', 'LOWER', or 'EXACT'
    
    Returns:
        List of pattern dictionaries with converted patterns
    """
    if case_mode == 'EXACT':
        return patterns
    
    converted = []
    for p in patterns:
        converted_pattern = p.copy()
        converted_pattern['pattern'] = convert_pattern_case(p['pattern'], case_mode)
        converted.append(converted_pattern)
    
    return converted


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
    max_passes = 5
    
    try:
        project_params = project.parameters
        
        pending_params = []
        for param_data in parameters:
            param_name = param_data['name']
            
            # Skip if parameter doesn't exist in project
            if param_name not in project_params:
                log(f"    ⚠️  Parameter '{param_name}' not found in project")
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
                        log(f"    ⚠️  Could not set parameter '{param_name}': {e}")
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
                log(f"    ⚠️  Could not set parameter '{param_name}': {e}")
                skipped += 1
        
        # Final save
        if pending_params and applied > 0:
            project_params.save()
    
    except Exception as e:
        log(f"    ⚠️  Error applying parameters: {e}")
    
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
        log(f"  ⚠️  Warning: Could not parse enum value '{value}' for {enum_class.__name__}")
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
        log(f"    ℹ️  No database link (file-based source)")
    
    if not cdc_type:
        raise ValueError(f"Invalid CDC type: {source_data['cdc_type']}")
    
    if not src_type:
        raise ValueError(f"Invalid source type: {source_data['source_type']}")
    
    if not database_type:
        raise ValueError(f"Invalid database type: {source_data['database_type']}")
    
    # Create source and apply build_flag (PATCH) — API requires domain_id on both; SDK omits it.
    with _ensure_domain_id_on_source_create(project._client, source_data.get("domain_id")):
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
                        log(f"    ⚠️  Could not set parameter '{param_name}': {e}")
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
                log(f"    ⚠️  Could not set parameter '{param_name}': {e}")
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
        log(f"    ⚠️  Error applying parameters: {e}")
    
    return applied, skipped, unchanged, skipped_details


def save_skipped_parameters_to_csv(skipped_params: List[Dict], filename: str):
    """Save skipped parameters to CSV file for manual review"""
    if not skipped_params:
        log(f"\n✓ No skipped parameters - all applicable parameters were set successfully!")
        return
    
    fieldnames = ['source_name', 'parameter_name', 'parameter_value', 'error']
    
    with open(filename, 'w', encoding='utf-8', newline='') as csvfile:
        writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
        writer.writeheader()
        
        for param in skipped_params:
            writer.writerow(param)
    
    log(f"\n📄 Skipped parameters saved to: {filename}")
    log(f"   Review this file to see which parameters need manual attention.")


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
            log(f"      ⚠️  Could not add object exclusion '{exclusion['pattern']}': {e}")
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
            log(f"      ⚠️  Could not add attribute exclusion '{exclusion['pattern']}': {e}")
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
            log(f"      ⚠️  Could not add name removal pattern '{pattern['pattern']}': {e}")
    return applied


def apply_object_splits_to_release(release, signature_objects_data: List[Dict]) -> Tuple[int, int, int]:
    """Apply object splits to a release
    
    Args:
        release: The SourceRelease object (not just the ID)
        signature_objects_data: List of signature object configurations
    
    Returns:
        Tuple of (created, skipped, failed) counts
    """
    created = 0
    skipped = 0
    failed = 0
    
    # Filter to only split objects
    split_objects = [obj for obj in signature_objects_data if obj.get('is_split')]
    
    if not split_objects:
        return created, skipped, failed
    
    try:
        # Get all source objects from the release using the release's objects property
        source_objects = release.objects
        source_objects_map = {obj.name.lower(): obj for obj in source_objects}
        
        for split_obj_data in split_objects:
            split_name = split_obj_data['name']
            split_info = split_obj_data.get('split_info', {})
            parent_name = split_info.get('parent_table_name')
            
            if not parent_name:
                log(f"        ⚠️  No parent table found for split '{split_name}'")
                skipped += 1
                continue
            
            # Check if split already exists
            if split_name.lower() in source_objects_map:
                log(f"        ℹ️  Split '{split_name}' already exists")
                skipped += 1
                continue
            
            # Find parent object
            if parent_name.lower() not in source_objects_map:
                log(f"        ⚠️  Parent table '{parent_name}' not found for split '{split_name}'")
                failed += 1
                continue
            
            parent_obj = source_objects_map[parent_name.lower()]
            
            try:
                # Get the attributes that should be in the split from the YAML
                split_attribute_names = []
                if split_obj_data.get('attributes'):
                    split_attribute_names = [attr['name'] for attr in split_obj_data['attributes']]
                
                # Get parent object's attributes and filter to only those in the split
                parent_attributes = parent_obj.attributes
                split_attributes = []
                
                if split_attribute_names:
                    # Case-insensitive matching
                    parent_attr_map = {attr.name.lower(): attr for attr in parent_attributes}
                    for attr_name in split_attribute_names:
                        if attr_name.lower() in parent_attr_map:
                            split_attributes.append(parent_attr_map[attr_name.lower()])
                
                # Create the split with the specified attributes - this returns the created split object
                split_obj = parent_obj.create_split(
                    split_table_name=split_name,
                    auto_sync_constraints=split_info.get('auto_sync_constraints', False),
                    auto_sync_referencing_constraints=split_info.get('auto_sync_referencing_constraints', False),
                    auto_sync_attributes=split_info.get('auto_sync_attributes', False),
                    deduplicate_data_on_load=split_info.get('deduplicate_data_on_load', False),
                    filter_expression=split_info.get('filter_expression', ''),
                    attributes=split_attributes if split_attributes else None
                )
                
                # Now apply the object-level settings to the split object
                try:
                    # Parse and set object type
                    if split_obj_data.get('object_type'):
                        obj_type_str = split_obj_data['object_type']
                        try:
                            new_object_type = SourceObjectTypes(obj_type_str)
                        except ValueError:
                            # Try by name
                            for obj_type in SourceObjectTypes:
                                if obj_type.name == obj_type_str or obj_type.value == obj_type_str:
                                    new_object_type = obj_type
                                    break
                            else:
                                new_object_type = None
                        
                        if new_object_type and split_obj.object_type != new_object_type:
                            split_obj.object_type = new_object_type
                    
                    # Set CDC type
                    if split_obj_data.get('cdc_type'):
                        try:
                            new_cdc_type = CdcTypes(split_obj_data['cdc_type'])
                            if split_obj.cdc_type != new_cdc_type:
                                split_obj.cdc_type = new_cdc_type
                        except ValueError:
                            pass
                    
                    # Set multi_active
                    if split_obj_data.get('multi_active') is not None and split_obj.multi_active != split_obj_data['multi_active']:
                        split_obj.multi_active = split_obj_data['multi_active']
                    
                    # Set comment
                    if split_obj_data.get('comment') and split_obj.comment != split_obj_data['comment']:
                        split_obj.comment = split_obj_data['comment']
                    
                    # Set enabled/disabled status
                    if split_obj_data.get('enabled') is not None and split_obj.enabled != split_obj_data['enabled']:
                        split_obj.enabled = split_obj_data['enabled']
                    
                    # Set disabled reason
                    if split_obj_data.get('disabled_reason') and split_obj.disabled_reason != split_obj_data['disabled_reason']:
                        split_obj.disabled_reason = split_obj_data['disabled_reason']
                    
                except Exception as settings_err:
                    log(f"        ⚠️  Could not apply all settings to split '{split_name}': {settings_err}")
                
                created += 1
                log(f"        ✓ Created object split '{split_name}' from '{parent_name}' with {len(split_attributes)} attribute(s) and applied settings")
            except Exception as e:
                log(f"        ⚠️  Failed to create object split '{split_name}': {e}")
                failed += 1
    
    except Exception as e:
        log(f"        ⚠️  Error applying object splits: {e}")
    
    return created, skipped, failed


def apply_satellite_splits_to_release(release, satellite_splits_data: List[Dict]) -> Tuple[int, int, int]:
    """Apply satellite splits to a release
    
    Returns:
        Tuple of (created, skipped, failed) counts
    """
    created = 0
    skipped = 0
    failed = 0
    
    if not satellite_splits_data:
        return created, skipped, failed
    
    try:
        # Get all satellites from the release
        satellites = release.sats
        # Use case-insensitive matching for satellite names
        satellites_map = {sat.name.lower(): sat for sat in satellites.values()}
        
        for split_data in satellite_splits_data:
            sat_name = split_data['satellite_name']
            split_name = split_data['split_name']
            split_attributes_names = split_data.get('split_attributes', [])
            
            # Find the satellite
            if sat_name.lower() not in satellites_map:
                log(f"        ⚠️  Satellite '{sat_name}' not found")
                skipped += 1
                continue
            
            satellite = satellites_map[sat_name.lower()]
            
            # Check if split already exists
            try:
                existing_splits = satellite.splits
                if any(s.name == split_name for s in existing_splits.values()):
                    log(f"        ℹ️  Satellite split '{split_name}' already exists")
                    skipped += 1
                    continue
            except:
                pass
            
            try:
                # Get satellite attributes that match the split
                from vaultspeed_sdk.source.release import SourceSatAttribute
                sat_attributes = satellite.attributes
                
                # Find attributes by name
                split_attributes = []
                for attr_name in split_attributes_names:
                    matching_attr = next(
                        (attr for attr in sat_attributes.values() if attr.name.lower() == attr_name.lower()), 
                        None
                    )
                    if matching_attr:
                        split_attributes.append(matching_attr)
                
                if not split_attributes:
                    log(f"        ⚠️  No matching attributes found for satellite split '{split_name}'")
                    failed += 1
                    continue
                
                # Create the satellite split
                satellite.create_split(
                    name=split_name,
                    reason=f"Imported from YAML",
                    attributes=split_attributes
                )
                created += 1
                log(f"        ✓ Created satellite split '{split_name}' for '{sat_name}'")
            except Exception as e:
                log(f"        ⚠️  Failed to create satellite split '{split_name}': {e}")
                failed += 1
    
    except Exception as e:
        log(f"        ⚠️  Error applying satellite splits: {e}")
    
    return created, skipped, failed


def apply_hub_types_to_release(release, hubs_data: List[Dict]) -> Tuple[int, int, int]:
    """Apply hub types (single/multi master) to a release
    
    Returns:
        Tuple of (applied, skipped, failed) counts
    """
    applied = 0
    skipped = 0
    failed = 0
    
    if not hubs_data:
        return applied, skipped, failed
    
    try:
        # Get all hubs from the release
        hubs = release.hubs
        hubs_map = {hub.name.lower(): hub for hub in hubs.values()}
        
        for hub_data in hubs_data:
            hub_name = hub_data['name']
            hub_type_str = hub_data['hub_type']
            
            # Find the hub in the release
            if hub_name.lower() not in hubs_map:
                log(f"        ⚠️  Hub '{hub_name}' not found in release")
                skipped += 1
                continue
            
            hub = hubs_map[hub_name.lower()]
            
            try:
                # Parse the hub type
                try:
                    new_hub_type = HubTypes(hub_type_str)
                except ValueError:
                    # Try by name
                    for ht in HubTypes:
                        if ht.name == hub_type_str or ht.value == hub_type_str:
                            new_hub_type = ht
                            break
                    else:
                        log(f"        ⚠️  Invalid hub type '{hub_type_str}' for hub '{hub_name}'")
                        failed += 1
                        continue
                
                # Update the hub type if different
                if hub.hub_type != new_hub_type:
                    hub.hub_type = new_hub_type
                    applied += 1
                else:
                    skipped += 1
                
            except Exception as e:
                log(f"        ⚠️  Failed to update hub '{hub_name}': {e}")
                failed += 1
    
    except Exception as e:
        log(f"        ⚠️  Error applying hub types: {e}")
    
    return applied, skipped, failed


def apply_signature_objects_to_release(release, signature_objects_data: List[Dict]) -> Tuple[int, int, int]:
    """Apply signature objects (SourceObjects with their object types) to a release
    
    Args:
        release: The SourceRelease object (not just the ID)
        signature_objects_data: List of signature object configurations
    
    Returns:
        Tuple of (applied, skipped, failed) counts
    """
    applied = 0
    skipped = 0
    failed = 0
    
    if not signature_objects_data:
        return applied, skipped, failed
    
    try:
        # Get all source objects from the release using the release's objects property
        source_objects = release.objects
        source_objects_map = {obj.name.lower(): obj for obj in source_objects}
        
        for sig_obj_data in signature_objects_data:
            obj_name = sig_obj_data['name']
            obj_type_str = sig_obj_data['object_type']
            
            # Find the object in the release
            if obj_name.lower() not in source_objects_map:
                log(f"        ⚠️  Object '{obj_name}' not found in release")
                skipped += 1
                continue
            
            source_obj = source_objects_map[obj_name.lower()]
            
            try:
                # Parse the object type
                try:
                    new_object_type = SourceObjectTypes(obj_type_str)
                except ValueError:
                    # Try by name
                    for obj_type in SourceObjectTypes:
                        if obj_type.name == obj_type_str or obj_type.value == obj_type_str:
                            new_object_type = obj_type
                            break
                    else:
                        log(f"        ⚠️  Invalid object type '{obj_type_str}' for object '{obj_name}'")
                        failed += 1
                        continue
                
                # Update the object type if different
                if source_obj.object_type != new_object_type:
                    source_obj.object_type = new_object_type
                    applied += 1
                else:
                    skipped += 1
                
                # Update CDC type if different
                if sig_obj_data.get('cdc_type'):
                    try:
                        new_cdc_type = CdcTypes(sig_obj_data['cdc_type'])
                        if source_obj.cdc_type != new_cdc_type:
                            source_obj.cdc_type = new_cdc_type
                    except ValueError:
                        log(f"        ⚠️  Invalid CDC type '{sig_obj_data['cdc_type']}' for object '{obj_name}'")
                
                # Update other properties if different
                if sig_obj_data.get('short_name') and source_obj.short_name != sig_obj_data['short_name']:
                    source_obj.short_name = sig_obj_data['short_name']
                
                if sig_obj_data.get('abbreviated_name') and source_obj.abbreviated_name != sig_obj_data['abbreviated_name']:
                    source_obj.abbreviated_name = sig_obj_data['abbreviated_name']
                
                if sig_obj_data.get('multi_active') is not None and source_obj.multi_active != sig_obj_data['multi_active']:
                    source_obj.multi_active = sig_obj_data['multi_active']
                
                if sig_obj_data.get('comment') and source_obj.comment != sig_obj_data['comment']:
                    source_obj.comment = sig_obj_data['comment']
                
                # Update enabled/disabled status
                if sig_obj_data.get('enabled') is not None and source_obj.enabled != sig_obj_data['enabled']:
                    source_obj.enabled = sig_obj_data['enabled']
                
                # Update disabled reason if object is disabled
                if sig_obj_data.get('disabled_reason') and source_obj.disabled_reason != sig_obj_data['disabled_reason']:
                    source_obj.disabled_reason = sig_obj_data['disabled_reason']
                
                # Apply attribute properties (PK, BK, nullable, etc.)
                if sig_obj_data.get('attributes'):
                    try:
                        # Get all attributes from the source object
                        obj_attributes = source_obj.attributes
                        # Use case-insensitive matching for attribute names
                        obj_attributes_map = {attr.name.lower(): attr for attr in obj_attributes}
                        
                        # First, check current state of all attributes
                        current_pk_attrs = set()
                        current_bk_attrs = set()
                        current_universal_id_attrs = set()
                        current_non_historic_attrs = set()
                        current_mass_storage_attrs = set()
                        current_unique_key_attrs = set()
                        current_subsequence_attrs = set()
                        current_modification_attrs = set()
                        current_unique_id_attrs = set()
                        
                        for attr in obj_attributes:
                            if hasattr(attr, 'primary_key') and attr.primary_key:
                                current_pk_attrs.add(attr.name.lower())
                            if hasattr(attr, 'business_key') and attr.business_key:
                                current_bk_attrs.add(attr.name.lower())
                            if hasattr(attr, 'universal_identifier') and attr.universal_identifier:
                                current_universal_id_attrs.add(attr.name.lower())
                            if hasattr(attr, 'non_historic') and attr.non_historic:
                                current_non_historic_attrs.add(attr.name.lower())
                            if hasattr(attr, 'mass_storage') and attr.mass_storage:
                                current_mass_storage_attrs.add(attr.name.lower())
                            if hasattr(attr, 'unique_key') and attr.unique_key:
                                current_unique_key_attrs.add(attr.name.lower())
                            if hasattr(attr, 'subsequence_attribute') and attr.subsequence_attribute:
                                current_subsequence_attrs.add(attr.name.lower())
                            if hasattr(attr, 'modification_attribute') and attr.modification_attribute:
                                current_modification_attrs.add(attr.name.lower())
                            if hasattr(attr, 'unique_identifier') and attr.unique_identifier:
                                current_unique_id_attrs.add(attr.name.lower())
                        
                        # Build target state from YAML
                        target_pk_attrs = set()
                        target_bk_attrs = set()
                        target_universal_id_attrs = set()
                        target_non_historic_attrs = set()
                        target_mass_storage_attrs = set()
                        target_unique_key_attrs = set()
                        target_subsequence_attrs = set()
                        target_modification_attrs = set()
                        target_unique_id_attrs = set()
                        
                        for attr_data in sig_obj_data['attributes']:
                            attr_name = attr_data['name']
                            if attr_data.get('primary_key'):
                                target_pk_attrs.add(attr_name.lower())
                            if attr_data.get('business_key'):
                                target_bk_attrs.add(attr_name.lower())
                            if attr_data.get('universal_identifier'):
                                target_universal_id_attrs.add(attr_name.lower())
                            if attr_data.get('non_historic'):
                                target_non_historic_attrs.add(attr_name.lower())
                            if attr_data.get('mass_storage'):
                                target_mass_storage_attrs.add(attr_name.lower())
                            if attr_data.get('unique_key'):
                                target_unique_key_attrs.add(attr_name.lower())
                            if attr_data.get('subsequence_attribute'):
                                target_subsequence_attrs.add(attr_name.lower())
                            if attr_data.get('modification_attribute'):
                                target_modification_attrs.add(attr_name.lower())
                            if attr_data.get('unique_identifier'):
                                target_unique_id_attrs.add(attr_name.lower())
                        
                        # Apply changes only where needed
                        for attr_data in sig_obj_data['attributes']:
                            attr_name = attr_data['name']
                            
                            if attr_name.lower() in obj_attributes_map:
                                attr = obj_attributes_map[attr_name.lower()]
                                
                                # Set primary_key based on target state
                                if hasattr(attr, 'primary_key'):
                                    target_pk = attr_name.lower() in target_pk_attrs
                                    if attr.primary_key != target_pk:
                                        attr.primary_key = target_pk
                                
                                # Set business_key based on target state
                                if hasattr(attr, 'business_key'):
                                    target_bk = attr_name.lower() in target_bk_attrs
                                    if attr.business_key != target_bk:
                                        attr.business_key = target_bk
                                
                                # Set universal_identifier based on target state
                                if hasattr(attr, 'universal_identifier'):
                                    target_universal_id = attr_name.lower() in target_universal_id_attrs
                                    if attr.universal_identifier != target_universal_id:
                                        attr.universal_identifier = target_universal_id
                                
                                # Set non_historic based on target state
                                if hasattr(attr, 'non_historic'):
                                    target_non_historic = attr_name.lower() in target_non_historic_attrs
                                    if attr.non_historic != target_non_historic:
                                        attr.non_historic = target_non_historic
                                
                                # Set mass_storage based on target state
                                if hasattr(attr, 'mass_storage'):
                                    target_mass_storage = attr_name.lower() in target_mass_storage_attrs
                                    if attr.mass_storage != target_mass_storage:
                                        attr.mass_storage = target_mass_storage
                                
                                # Set unique_key based on target state
                                if hasattr(attr, 'unique_key'):
                                    target_unique_key = attr_name.lower() in target_unique_key_attrs
                                    # Note: unique_key doesn't have a setter, it's read-only
                                    # This is derived from the attribute types
                                
                                # Set subsequence_attribute based on target state
                                if hasattr(attr, 'subsequence_attribute'):
                                    target_subsequence = attr_name.lower() in target_subsequence_attrs
                                    if attr.subsequence_attribute != target_subsequence:
                                        attr.subsequence_attribute = target_subsequence
                                
                                # Set modification_attribute based on target state
                                if hasattr(attr, 'modification_attribute'):
                                    target_modification = attr_name.lower() in target_modification_attrs
                                    if attr.modification_attribute != target_modification:
                                        attr.modification_attribute = target_modification
                                
                                # Set unique_identifier based on target state
                                if hasattr(attr, 'unique_identifier'):
                                    target_unique_id = attr_name.lower() in target_unique_id_attrs
                                    if attr.unique_identifier != target_unique_id:
                                        attr.unique_identifier = target_unique_id
                                
                                # Update nullable
                                if attr_data.get('nullable') is not None and hasattr(attr, 'nullable'):
                                    if attr.nullable != attr_data['nullable']:
                                        attr.nullable = attr_data['nullable']
                                
                                # Update selected
                                if attr_data.get('selected') is not None and hasattr(attr, 'selected'):
                                    if attr.selected != attr_data['selected']:
                                        attr.selected = attr_data['selected']
                    except Exception as attr_err:
                        log(f"        ⚠️  Could not apply attributes for '{obj_name}': {attr_err}")
                
            except Exception as e:
                log(f"        ⚠️  Failed to update object '{obj_name}': {e}")
                failed += 1
    
    except Exception as e:
        log(f"        ⚠️  Error applying signature objects: {e}")
    
    return applied, skipped, failed


def apply_relationships_to_release(release, signature_objects_data: List[Dict]) -> Tuple[int, int, int]:
    """Apply relationships (foreign keys) to objects in a release
    
    Args:
        release: The SourceRelease object
        signature_objects_data: List of signature object configurations with relationships
    
    Returns:
        Tuple of (created, skipped, failed) counts
    """
    created = 0
    skipped = 0
    failed = 0
    
    try:
        # Get all source objects from the release
        source_objects = release.objects
        source_objects_map = {obj.name.lower(): obj for obj in source_objects}
        
        # Build a map of parent objects for split objects and track auto_sync settings
        split_parent_map = {}
        split_auto_sync_map = {}
        for sig_obj_data in signature_objects_data:
            if sig_obj_data.get('is_split') and sig_obj_data.get('split_info'):
                split_name = sig_obj_data['name'].lower()
                parent_name = sig_obj_data['split_info'].get('parent_table_name', '').lower()
                auto_sync_refs = sig_obj_data['split_info'].get('auto_sync_referencing_constraints', False)
                if parent_name:
                    split_parent_map[split_name] = parent_name
                    split_auto_sync_map[split_name] = auto_sync_refs
        
        total_relationships = sum(len(obj.get('relationships', [])) for obj in signature_objects_data)
        log(f"        Found {total_relationships} relationship(s) to process across {len(signature_objects_data)} object(s)")
        
        for sig_obj_data in signature_objects_data:
            obj_name = sig_obj_data['name']
            relationships_data = sig_obj_data.get('relationships', [])
            
            if not relationships_data:
                continue
            
            log(f"        Processing {len(relationships_data)} relationship(s) for object '{obj_name}'")
            
            # Find the object in the release (case-insensitive)
            if obj_name.lower() not in source_objects_map:
                log(f"        ⚠️  Object '{obj_name}' not found for relationship import")
                continue
            
            source_obj = source_objects_map[obj_name.lower()]
            
            # Get existing relationships for this object to avoid duplicates
            try:
                existing_relationships = source_obj.relationships
                # Build a set of existing relationship signatures (name + ref_object + attributes)
                existing_rel_signatures = set()
                for rel in existing_relationships:
                    # Create a signature: rel_name|ref_object|from_attr1:to_attr1,from_attr2:to_attr2,...
                    attr_pairs = []
                    try:
                        for rel_attr in rel.attributes:
                            attr_pairs.append(f"{rel_attr.attribute_name.lower()}:{rel_attr.ref_attribute_name.lower()}")
                    except:
                        pass
                    signature = f"{rel.name.lower()}|{rel.ref_object_name.lower()}|{','.join(sorted(attr_pairs))}"
                    existing_rel_signatures.add(signature)
            except:
                existing_rel_signatures = set()
            
            parent_rel_signatures = set()
            is_split = obj_name.lower() in split_parent_map
            auto_syncs_parent_refs = is_split and split_auto_sync_map.get(obj_name.lower(), False)
            
            if is_split and auto_syncs_parent_refs:
                parent_name = split_parent_map[obj_name.lower()]
                if parent_name in source_objects_map:
                    try:
                        parent_obj = source_objects_map[parent_name]
                        parent_relationships = parent_obj.relationships
                        for rel in parent_relationships:
                            attr_pairs = []
                            try:
                                for rel_attr in rel.attributes:
                                    attr_pairs.append(f"{rel_attr.attribute_name.lower()}:{rel_attr.ref_attribute_name.lower()}")
                            except:
                                pass

                            signature = f"{rel.ref_object_name.lower()}|{','.join(sorted(attr_pairs))}"
                            parent_rel_signatures.add(signature)
                    except Exception as e:
                        log(f"        ⚠️  Could not check parent relationships: {e}")
            
            # Create each relationship
            for rel_data in relationships_data:
                rel_name = rel_data['name']
                ref_object_name = rel_data['ref_object_name']
                driving_key = rel_data.get('driving_key', False)
                rel_attributes = rel_data.get('attributes', [])
                
                # Build signature for this relationship to check for exact duplicates
                attr_pairs = []
                for rel_attr in rel_attributes:
                    attr_pairs.append(f"{rel_attr['from_attribute'].lower()}:{rel_attr['to_attribute'].lower()}")
                rel_signature = f"{rel_name.lower()}|{ref_object_name.lower()}|{','.join(sorted(attr_pairs))}"
                
                # Check if relationship already exists on this object
                if rel_signature in existing_rel_signatures:
                    log(f"        ℹ️  Relationship '{rel_name}' already exists on '{obj_name}'")
                    skipped += 1
                    continue
                
                if auto_syncs_parent_refs and parent_rel_signatures:
                    parent_check_signature = f"{ref_object_name.lower()}|{','.join(sorted(attr_pairs))}"
                    if parent_check_signature in parent_rel_signatures:
                        log(f"        ℹ️  Skipping '{rel_name}' on auto-synced split '{obj_name}' (inherited from parent)")
                        skipped += 1
                        continue
                
                # Find the referenced object (case-insensitive)
                if ref_object_name.lower() not in source_objects_map:
                    log(f"        ⚠️  Referenced object '{ref_object_name}' not found for relationship '{rel_name}'")
                    failed += 1
                    continue
                
                ref_obj = source_objects_map[ref_object_name.lower()]
                
                try:
                    # Build the attribute pairs for the relationship
                    source_obj_attrs = source_obj.attributes
                    source_obj_attr_map = {attr.name.lower(): attr for attr in source_obj_attrs}
                    ref_obj_attrs = ref_obj.attributes
                    ref_obj_attr_map = {attr.name.lower(): attr for attr in ref_obj_attrs}
                    
                    attribute_pairs = []
                    for rel_attr in rel_attributes:
                        from_attr_name = rel_attr['from_attribute']
                        to_attr_name = rel_attr['to_attribute']
                        
                        # Get the attribute objects (case-insensitive)
                        from_attr = source_obj_attr_map.get(from_attr_name.lower())
                        to_attr = ref_obj_attr_map.get(to_attr_name.lower())
                        
                        if from_attr and to_attr:
                            attribute_pairs.append((from_attr, to_attr))
                        else:
                            if not from_attr:
                                log(f"        ⚠️  Attribute '{from_attr_name}' not found on '{obj_name}'")
                            if not to_attr:
                                log(f"        ⚠️  Attribute '{to_attr_name}' not found on '{ref_object_name}'")
                    
                    if not attribute_pairs:
                        log(f"        ⚠️  No valid attribute pairs for relationship '{rel_name}'")
                        failed += 1
                        continue
                    
                    # Create the relationship
                    source_obj.create_relationship(
                        ref_object=ref_obj,
                        attributes=attribute_pairs,
                        name=rel_name,
                        driving_key=driving_key
                    )
                    created += 1
                    log(f"        ✓ Created relationship '{rel_name}' on '{obj_name}' -> '{ref_object_name}'")
                    
                except Exception as e:
                    log(f"        ⚠️  Failed to create relationship '{rel_name}': {e}")
                    failed += 1
    
    except Exception as e:
        log(f"        ⚠️  Error applying relationships: {e}")
    
    return created, skipped, failed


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
                log(f"      ⚠️  Release {release_number} already exists, skipping")
                skipped += 1
                continue
        
        try:
            create_source_release(
                client=source._client,
                src_id=source.identifier,
                release_number=float(release_number),
                release_comment=release_data.get('comment', ''),
                keep=ReleaseParts.NOTHING,
                import_src_mtd=True
            )
            created += 1
        except Exception as e:
            log(f"      ⚠️  Could not create release {release_number}: {e}")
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
        log(f"    ⏳ Fetching objects from source system via agent...")
        fetched_objects = source.get_source_objects(refresh=True)  # refresh=True fetches from agent
        log(f"    ✓ Objects retrieved from source system")
        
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
            log(f"    ⏳ Selecting {len(objects_to_select)} source object(s)...")
            source.select_source_objects(objects=objects_to_select, selected=True)
            log(f"    ✓ Selected {len(objects_to_select)} object(s)")
        else:
            log(f"    ⚠️  No matching objects to select")
                
    except Exception as e:
        log(f"      ⚠️  Error fetching/comparing objects: {e}")
    
    return matched, new_objects, missing_objects, status_changes


def import_project(client: Client, yaml_file: str) -> Project:
    """Import project from YAML file
    
    Returns:
        The target project that was created or selected
    """
    # Read YAML file
    log(f"\n⏳ Reading YAML file...")
    try:
        yaml_data = read_project_yaml(yaml_file)
        project_data = yaml_data.get('project', {})
        project_name = project_data.get('name', 'Unknown')
        project_description = project_data.get('description', '')
        parameters_data = project_data.get('parameters', [])
        
        log(f"✓ Found project '{project_name}'")
        log(f"  - Description: {project_description}")
        log(f"  - {len(parameters_data)} parameter(s)")
    except FileNotFoundError as e:
        log(f"❌ Error: {e}")
        return None
    except Exception as e:
        log(f"❌ Error reading YAML file: {e}")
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
        log(f"\n🔨 Creating new project '{project_name}'...")
        try:
            target_project = create_project(
                client=client,
                name=project_name,
                description=project_description
            )
            log(f"    ✓ Project created (ID: {target_project.identifier})")
            action = "created"
        except Exception as e:
            log(f"    ❌ Failed to create project: {e}")
            return None
    
    elif choice == "2":
        # Update existing project
        if not projects:
            log("No projects found to update")
            return None
        
        project_idx = int(input(f"\nSelect target project to update (1-{len(projects)}): ").strip()) - 1
        if project_idx < 0 or project_idx >= len(projects):
            log("Invalid project selection")
            return None
        
        target_project = projects[project_idx]
        log(f"\n📝 Updating project '{target_project.name}'...")
        
        # Optionally update name and description
        update_metadata = input(f"Update project name and description? (yes/no) [no]: ").strip().lower()
        if update_metadata == 'yes':
            try:
                target_project.name = project_name
                target_project.description = project_description
                log(f"    ✓ Updated project metadata")
            except Exception as e:
                log(f"    ⚠️  Could not update project metadata: {e}")
        
        action = "updated"
    else:
        log("Invalid choice")
        return None
    
    # Apply parameters
    applied = 0
    skipped = 0
    unchanged = 0
    if parameters_data:
        log(f"\n⏳ Applying parameters to project '{target_project.name}'...")
        applied, skipped, unchanged = apply_parameters_to_project(target_project, parameters_data)
        log(f"    ✓ Applied {applied} parameter(s), {unchanged} unchanged, {skipped} skipped")
    
    # Summary
    log(f"\n{'=' * 60}")
    print("IMPORT SUMMARY")
    log(f"{'=' * 60}")
    print(f"Action: Project {action}")
    print(f"Project: {target_project.name}")
    if parameters_data:
        print(f"Parameters:")
        print(f"  - Applied: {applied}")
        print(f"  - Unchanged: {unchanged}")
        print(f"  - Skipped: {skipped}")
    log(f"{'=' * 60}")
    
    return target_project


def import_sources(client: Client, yaml_file: str, target_project: Project = None, system: System = None):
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
            log("⚠️  No sources found in YAML file")
            return
            
        log(f"✓ Found {len(sources_data)} source(s) from project '{project_name}'")
        log(f"  - {total_params} parameter(s)")
        log(f"  - {total_obj_exclusions} object exclusion(s)")
        log(f"  - {total_attr_exclusions} attribute exclusion(s)")
        log(f"  - {total_name_patterns} name removal pattern(s)")
        log(f"  - {total_releases} release(s)")
    except Exception as e:
        log(f"❌ Error reading sources from YAML: {e}")
        return
    
    # If no target project provided, determine if this is a single source import
    if target_project is None:
        # Get all projects
        projects = get_projects(client)
        
        # Check if this is a single source import (no project parameters)
        project_data = yaml_data.get('project', {})
        has_parameters = len(project_data.get('parameters', [])) > 0
        
        if not has_parameters:
            # Single source import - auto-select or create project with matching name
            log(f"\n🔍 Looking for existing project '{project_name}'...")
            matching_project = next((p for p in projects if p.name.lower() == project_name.lower()), None)
            
            if matching_project:
                log(f"✓ Found existing project '{matching_project.name}' - using it automatically")
                target_project = matching_project
            else:
                log(f"✓ No existing project found - creating new project '{project_name}'...")
                try:
                    project_description = project_data.get('description', '')
                    target_project = create_project(
                        client=client,
                        name=project_name,
                        description=project_description
                    )
                    log(f"    ✓ Project created (ID: {target_project.identifier})")
                except Exception as e:
                    log(f"    ❌ Failed to create project: {e}")
                    return
        else:
            # Full project import - ask user to select project
            print(f"\nTarget Projects ({len(projects)}):")
            for i, project in enumerate(projects, 1):
                print(f"  {i}. {project.name}")
            if not projects:
                print("No projects found")
                return
            
            project_idx = int(input(f"\nSelect target project (1-{len(projects)}): ")) - 1
            target_project = projects[project_idx]
    else:
        log(f"\n✓ Using target project: {target_project.name}")
    
    # Get existing sources in target project to check for duplicates
    log(f"\n⏳ Checking existing sources in '{target_project.name}'...")
    try:
        existing_sources = get_sources(client, target_project.identifier)
        existing_source_names = {src.name for src in existing_sources}
    except Exception:
        # No sources exist in the project yet
        existing_sources = []
        existing_source_names = set()
    
    # Get database links
    log(f"\n⏳ Loading database links...")
    db_links = get_database_links(client)
    db_link_map = {link.name: link for link in db_links}
    log(f"✓ Found {len(db_links)} database link(s)")
    
    # Detect OBJECT_NAMES_CASE_SENSITIVE parameter and convert patterns if needed
    log(f"\n⏳ Checking OBJECT_NAMES_CASE_SENSITIVE parameter...")
    case_mode = get_object_names_case_sensitive(system)
    log(f"✓ OBJECT_NAMES_CASE_SENSITIVE is set to: {case_mode}")
    
    if case_mode != 'EXACT':
        log(f"  Converting patterns to {case_mode}CASE...")
        patterns_converted = 0
        for source_data in sources_data:
            # Convert object exclusions
            if source_data.get('object_exclusions'):
                source_data['object_exclusions'] = convert_patterns_in_list(
                    source_data['object_exclusions'], 
                    case_mode
                )
                patterns_converted += len(source_data['object_exclusions'])
            
            # Convert attribute exclusions
            if source_data.get('attribute_exclusions'):
                source_data['attribute_exclusions'] = convert_patterns_in_list(
                    source_data['attribute_exclusions'], 
                    case_mode
                )
                patterns_converted += len(source_data['attribute_exclusions'])
            
            # Convert name removal patterns
            if source_data.get('name_removal_patterns'):
                source_data['name_removal_patterns'] = convert_patterns_in_list(
                    source_data['name_removal_patterns'], 
                    case_mode
                )
                patterns_converted += len(source_data['name_removal_patterns'])
        
        log(f"✓ Converted {patterns_converted} pattern(s) to {case_mode}CASE")
        
        # Convert SCHEMA_ parameters in source parameters
        log(f"  Converting SCHEMA_ parameters to {case_mode}CASE...")
        schema_params_converted = 0
        for source_data in sources_data:
            if source_data.get('parameters'):
                for param in source_data['parameters']:
                    param_name = param.get('parameter_name', '')
                    if param_name.startswith('SCHEMA_'):
                        old_value = param.get('parameter_value', '')
                        if old_value and isinstance(old_value, str):
                            new_value = convert_pattern_case(old_value, case_mode)
                            if new_value != old_value:
                                param['parameter_value'] = new_value
                                schema_params_converted += 1
                                log(f"    '{param_name}': '{old_value}' → '{new_value}'")
        
        if schema_params_converted > 0:
            log(f"✓ Converted {schema_params_converted} SCHEMA_ parameter(s) to {case_mode}CASE")
    else:
        log(f"  Patterns will be imported as-is (EXACT case matching)")
        log(f"  SCHEMA_ parameters will be imported as-is (EXACT case matching)")
    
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
    log(f"\n{'=' * 60}")
    log("CREATING SOURCES")
    log(f"{'=' * 60}")
    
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
    total_signature_objects_applied = 0
    total_signature_objects_skipped = 0
    total_signature_objects_failed = 0
    total_hubs_applied = 0
    total_hubs_skipped = 0
    total_hubs_failed = 0
    total_object_splits_created = 0
    total_object_splits_skipped = 0
    total_object_splits_failed = 0
    total_sat_splits_created = 0
    total_sat_splits_skipped = 0
    total_sat_splits_failed = 0
    all_skipped_params = []  # Collect all skipped parameters
    
    for source_data in sources_data:
        source_name = source_data['source_name']
        
        # Check if source already exists
        if source_name in existing_source_names:
            if skip_existing:
                log(f"\n⏭️  Skipping '{source_name}' (already exists)")
                skipped_count += 1
                continue
            else:
                log(f"\n⚠️  '{source_name}' already exists - attempting to update parameters and patterns")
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
                        log(f"    ✓ Updated {applied} parameter(s), {unchanged} unchanged, {skipped_params} skipped")
                    
                    # Apply exclusions and patterns
                    if source_data.get('object_exclusions'):
                        applied = apply_exclusions_to_source(existing_source, source_data['object_exclusions'])
                        total_obj_exclusions_applied += applied
                        log(f"    ✓ Applied {applied} object exclusion(s)")
                    
                    if source_data.get('attribute_exclusions'):
                        applied = apply_attribute_exclusions_to_source(existing_source, source_data['attribute_exclusions'])
                        total_attr_exclusions_applied += applied
                        log(f"    ✓ Applied {applied} attribute exclusion(s)")
                    
                    if source_data.get('name_removal_patterns'):
                        applied = apply_name_removal_patterns_to_source(existing_source, source_data['name_removal_patterns'])
                        total_name_patterns_applied += applied
                        log(f"    ✓ Applied {applied} name removal pattern(s)")
                    
                    # Fetch and compare objects (before creating releases)
                    if source_data.get('objects'):
                        matched, new, missing, changed = fetch_and_compare_objects(existing_source, source_data['objects'])
                        total_objects_matched += matched
                        total_objects_new += new
                        total_objects_missing += missing
                        total_objects_status_changed += changed
                        log(f"    ✓ Objects: {matched} matched, {new} new, {missing} missing, {changed} status changed")
                    
                    # Apply releases (after objects are fetched)
                    if source_data.get('releases'):
                        log(f"    ⏳ Creating releases...")
                        created, skipped_rels = create_releases_for_source(existing_source, source_data['releases'], skip_existing=True)
                        total_releases_created += created
                        total_releases_skipped += skipped_rels
                        log(f"    ✓ Created {created} release(s), {skipped_rels} skipped")
                        
                        # Apply signature objects and hubs to releases
                        for release_data in source_data['releases']:
                            try:
                                releases = get_source_releases(client, existing_source.identifier)
                                matching_release = next((r for r in releases if float(r.number) == float(release_data['number'])), None)
                                
                                if matching_release:
                                    # Step 1: Apply signature objects to NON-SPLIT objects first
                                    if release_data.get('signature_objects'):
                                        # Filter out split objects for now
                                        non_split_objects = [obj for obj in release_data['signature_objects'] if not obj.get('is_split')]
                                        if non_split_objects:
                                            log(f"    ⏳ Applying signature objects to release {release_data['number']}...")
                                            applied, skipped, failed = apply_signature_objects_to_release(
                                                matching_release, 
                                                non_split_objects
                                            )
                                            total_signature_objects_applied += applied
                                            total_signature_objects_skipped += skipped
                                            total_signature_objects_failed += failed
                                            log(f"    ✓ Applied {applied} signature object(s), {skipped} unchanged, {failed} failed")
                                    
                                    # Step 2: Create object splits (BEFORE saving - needs editable release)
                                    if release_data.get('signature_objects'):
                                        split_objects = [obj for obj in release_data['signature_objects'] if obj.get('is_split')]
                                        if split_objects:
                                            log(f"    ⏳ Creating object splits in release {release_data['number']}...")
                                            created, skipped, failed = apply_object_splits_to_release(
                                                matching_release,
                                                release_data['signature_objects']
                                            )
                                            total_object_splits_created += created
                                            total_object_splits_skipped += skipped
                                            total_object_splits_failed += failed
                                            log(f"    ✓ Created {created} object split(s), {skipped} skipped, {failed} failed")
                                            
                                            if created > 0:
                                                log(f"    ⏳ Applying attribute keys to {created} split object(s)...")
                                                applied, skipped, failed = apply_signature_objects_to_release(
                                                    matching_release, 
                                                    split_objects
                                                )
                                                total_signature_objects_applied += applied
                                                total_signature_objects_skipped += skipped
                                                total_signature_objects_failed += failed
                                                log(f"    ✓ Applied {applied} split attribute key(s), {skipped} unchanged, {failed} failed")
                                    
                                    if release_data.get('signature_objects'):
                                        log(f"    ⏳ Creating relationships in release {release_data['number']}...")
                                        created, skipped, failed = apply_relationships_to_release(
                                            matching_release,
                                            release_data['signature_objects']
                                        )
                                        log(f"    ✓ Created {created} relationship(s), {skipped} skipped, {failed} failed")
                                    
                                    # Step 3: Save the release model (AFTER relationships)
                                    if release_data.get('signature_objects'):
                                        save_successful = False
                                        while not save_successful:
                                            try:
                                                log(f"    ⏳ Saving release model {release_data['number']}...")
                                                matching_release.save_model()
                                                log(f"    ✓ Release model saved")
                                                save_successful = True
                                            except Exception as e:
                                                print(f"\n❌ Could not save release model: {e}")
                                                print(f"\n⚠️  MANUAL INTERVENTION REQUIRED")
                                                print(f"    The release model could not be saved automatically.")
                                                print(f"    Please fix the issue manually in the VaultSpeed UI.")
                                                print(f"    Once fixed, press Enter to retry saving the release.\n")
                                                input("Press Enter to retry...")
                                                print(f"    🔄 Retrying save...\n")
                                    
                                    # Step 4: Apply hub types (after save)
                                    if release_data.get('hubs'):
                                        log(f"    ⏳ Applying hub types to release {release_data['number']}...")
                                        applied, skipped, failed = apply_hub_types_to_release(
                                            matching_release, 
                                            release_data['hubs']
                                        )
                                        total_hubs_applied += applied
                                        total_hubs_skipped += skipped
                                        total_hubs_failed += failed
                                        log(f"    ✓ Applied {applied} hub type(s), {skipped} unchanged, {failed} failed")
                                    
                                    # Step 5: Apply satellite splits (needs saved/locked release)
                                    if release_data.get('satellite_splits'):
                                        log(f"    ⏳ Creating satellite splits in release {release_data['number']}...")
                                        created, skipped, failed = apply_satellite_splits_to_release(
                                            matching_release,
                                            release_data['satellite_splits']
                                        )
                                        total_sat_splits_created += created
                                        total_sat_splits_skipped += skipped
                                        total_sat_splits_failed += failed
                                        log(f"    ✓ Created {created} satellite split(s), {skipped} skipped, {failed} failed")
                                    
                                    # Step 6: Lock the release (final step)
                                    try:
                                        log(f"    ⏳ Locking release {release_data['number']}...")
                                        matching_release.lock()
                                        log(f"    ✓ Release locked")
                                    except Exception as e:
                                        log(f"    ⚠️  Could not lock release: {e}")
                            except Exception as e:
                                log(f"    ⚠️  Could not apply release data: {e}")
                    
                    skipped_count += 1
                    continue
                except Exception as e:
                    log(f"    ❌ Failed to update: {e}")
                    failed_count += 1
                    continue
        
        # Create new source
        log(f"\n🔨 Creating source: {source_name}")
        try:
            source = create_source_from_data(client, target_project, source_data, db_link_map)
            log(f"    ✓ Source created (ID: {source.identifier})")
            created_count += 1
            
            # Apply parameters
            if source_data.get('parameters'):
                log(f"    ⏳ Applying parameters...")
                applied, skipped_params, unchanged, skipped_details = apply_parameters_to_source(
                    source, 
                    source_data['parameters']
                )
                total_params_applied += applied
                all_skipped_params.extend(skipped_details)
                log(f"    ✓ Applied {applied} parameter(s), {unchanged} unchanged, {skipped_params} skipped")
            
            # Apply object exclusions
            if source_data.get('object_exclusions'):
                log(f"    ⏳ Applying object exclusions...")
                applied = apply_exclusions_to_source(source, source_data['object_exclusions'])
                total_obj_exclusions_applied += applied
                log(f"    ✓ Applied {applied} object exclusion(s)")
            
            # Apply attribute exclusions
            if source_data.get('attribute_exclusions'):
                log(f"    ⏳ Applying attribute exclusions...")
                applied = apply_attribute_exclusions_to_source(source, source_data['attribute_exclusions'])
                total_attr_exclusions_applied += applied
                log(f"    ✓ Applied {applied} attribute exclusion(s)")
            
            # Apply name removal patterns
            if source_data.get('name_removal_patterns'):
                log(f"    ⏳ Applying name removal patterns...")
                applied = apply_name_removal_patterns_to_source(source, source_data['name_removal_patterns'])
                total_name_patterns_applied += applied
                log(f"    ✓ Applied {applied} name removal pattern(s)")
            
            # Fetch and compare objects (before creating releases)
            if source_data.get('objects'):
                matched, new, missing, changed = fetch_and_compare_objects(source, source_data['objects'])
                total_objects_matched += matched
                total_objects_new += new
                total_objects_missing += missing
                total_objects_status_changed += changed
                log(f"    ✓ Objects: {matched} matched, {new} new, {missing} missing, {changed} status changed")
            
            # Create releases (after objects are fetched)
            if source_data.get('releases'):
                log(f"    ⏳ Creating releases...")
                created, skipped_rels = create_releases_for_source(source, source_data['releases'], skip_existing=True)
                total_releases_created += created
                total_releases_skipped += skipped_rels
                log(f"    ✓ Created {created} release(s), {skipped_rels} skipped")
                
                # Apply signature objects and hubs to releases
                for release_data in source_data['releases']:
                    try:
                        releases = get_source_releases(client, source.identifier)
                        matching_release = next((r for r in releases if float(r.number) == float(release_data['number'])), None)
                        
                        if matching_release:
                            # Step 1: Apply signature objects to NON-SPLIT objects first
                            if release_data.get('signature_objects'):
                                # Filter out split objects for now
                                non_split_objects = [obj for obj in release_data['signature_objects'] if not obj.get('is_split')]
                                if non_split_objects:
                                    log(f"    ⏳ Applying signature objects to release {release_data['number']}...")
                                    applied, skipped, failed = apply_signature_objects_to_release(
                                        matching_release, 
                                        non_split_objects
                                    )
                                    total_signature_objects_applied += applied
                                    total_signature_objects_skipped += skipped
                                    total_signature_objects_failed += failed
                                    log(f"    ✓ Applied {applied} signature object(s), {skipped} unchanged, {failed} failed")
                            
                            # Step 2: Create object splits (BEFORE saving - needs editable release)
                            if release_data.get('signature_objects'):
                                split_objects = [obj for obj in release_data['signature_objects'] if obj.get('is_split')]
                                if split_objects:
                                    log(f"    ⏳ Creating object splits in release {release_data['number']}...")
                                    created, skipped, failed = apply_object_splits_to_release(
                                        matching_release,
                                        release_data['signature_objects']
                                    )
                                    total_object_splits_created += created
                                    total_object_splits_skipped += skipped
                                    total_object_splits_failed += failed
                                    log(f"    ✓ Created {created} object split(s), {skipped} skipped, {failed} failed")
                                    
                                    if created > 0:
                                        log(f"    ⏳ Applying attribute keys to {created} split object(s)...")
                                        applied, skipped, failed = apply_signature_objects_to_release(
                                            matching_release, 
                                            split_objects
                                        )
                                        total_signature_objects_applied += applied
                                        total_signature_objects_skipped += skipped
                                        total_signature_objects_failed += failed
                                        log(f"    ✓ Applied {applied} split attribute key(s), {skipped} unchanged, {failed} failed")
                            
                            if release_data.get('signature_objects'):
                                log(f"    ⏳ Creating relationships in release {release_data['number']}...")
                                created, skipped, failed = apply_relationships_to_release(
                                    matching_release,
                                    release_data['signature_objects']
                                )
                                log(f"    ✓ Created {created} relationship(s), {skipped} skipped, {failed} failed")
                            
                            # Step 3: Save the release model
                            if release_data.get('signature_objects'):
                                save_successful = False
                                while not save_successful:
                                    try:
                                        log(f"    ⏳ Saving release model {release_data['number']}...")
                                        matching_release.save_model()
                                        log(f"    ✓ Release model saved")
                                        save_successful = True
                                    except Exception as e:
                                        print(f"\n❌ Could not save release model: {e}")
                                        print(f"\n⚠️  MANUAL INTERVENTION REQUIRED")
                                        print(f"    The release model could not be saved automatically.")
                                        print(f"    Please fix the issue manually in the VaultSpeed UI.")
                                        print(f"    Once fixed, press Enter to retry saving the release.\n")
                                        input("Press Enter to retry...")
                                        print(f"    🔄 Retrying save...\n")
                            
                            # Step 4: Apply hub types (after save)
                            if release_data.get('hubs'):
                                log(f"    ⏳ Applying hub types to release {release_data['number']}...")
                                applied, skipped, failed = apply_hub_types_to_release(
                                    matching_release, 
                                    release_data['hubs']
                                )
                                total_hubs_applied += applied
                                total_hubs_skipped += skipped
                                total_hubs_failed += failed
                                log(f"    ✓ Applied {applied} hub type(s), {skipped} unchanged, {failed} failed")
                            
                            # Step 5: Apply satellite splits (needs saved/locked release)
                            if release_data.get('satellite_splits'):
                                log(f"    ⏳ Creating satellite splits in release {release_data['number']}...")
                                created, skipped, failed = apply_satellite_splits_to_release(
                                    matching_release,
                                    release_data['satellite_splits']
                                )
                                total_sat_splits_created += created
                                total_sat_splits_skipped += skipped
                                total_sat_splits_failed += failed
                                log(f"    ✓ Created {created} satellite split(s), {skipped} skipped, {failed} failed")
                            
                            # Step 6: Lock the release (final step)
                            try:
                                log(f"    ⏳ Locking release {release_data['number']}...")
                                matching_release.lock()
                                log(f"    ✓ Release locked")
                            except Exception as e:
                                log(f"    ⚠️  Could not lock release: {e}")
                    except Exception as e:
                        log(f"    ⚠️  Could not apply release data: {e}")
            
        except Exception as e:
            log(f"    ❌ Failed to create source: {e}")
            failed_count += 1
            continue
    
    # Save skipped parameters to CSV
    if all_skipped_params:
        skipped_filename = f"skipped_parameters_{target_project.name.replace(' ', '_')}.csv"
        save_skipped_parameters_to_csv(all_skipped_params, skipped_filename)
    
    # Summary
    log(f"\n{'=' * 60}")
    print("IMPORT SUMMARY")
    log(f"{'=' * 60}")
    print(f"Target Project: {target_project.name}")
    print(f"Sources:")
    print(f"  - Created: {created_count}")
    print(f"  - Skipped: {skipped_count}")
    print(f"  - Failed: {failed_count}")
    print(f"Parameters:")
    print(f"  - Applied: {total_params_applied}")
    print(f"  - Skipped: {len(all_skipped_params)}")
    log(f"Patterns:")
    log(f"  - Object Exclusions: {total_obj_exclusions_applied}")
    log(f"  - Attribute Exclusions: {total_attr_exclusions_applied}")
    log(f"  - Name Removal Patterns: {total_name_patterns_applied}")
    log(f"Releases:")
    print(f"  - Created: {total_releases_created}")
    print(f"  - Skipped: {total_releases_skipped}")
    log(f"Objects:")
    log(f"  - Matched: {total_objects_matched}")
    log(f"  - New (in source system): {total_objects_new}")
    log(f"  - Missing (not in source system): {total_objects_missing}")
    log(f"  - Status Changed: {total_objects_status_changed}")
    log(f"Signature Objects:")
    print(f"  - Applied: {total_signature_objects_applied}")
    print(f"  - Unchanged: {total_signature_objects_skipped}")
    print(f"  - Failed: {total_signature_objects_failed}")
    log(f"Hubs:")
    print(f"  - Applied: {total_hubs_applied}")
    print(f"  - Unchanged: {total_hubs_skipped}")
    print(f"  - Failed: {total_hubs_failed}")
    log(f"Object Splits:")
    print(f"  - Created: {total_object_splits_created}")
    print(f"  - Skipped: {total_object_splits_skipped}")
    print(f"  - Failed: {total_object_splits_failed}")
    log(f"Satellite Splits:")
    print(f"  - Created: {total_sat_splits_created}")
    print(f"  - Skipped: {total_sat_splits_skipped}")
    print(f"  - Failed: {total_sat_splits_failed}")
    log(f"{'=' * 60}")


