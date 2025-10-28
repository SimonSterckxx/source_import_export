#!/usr/bin/env python3
"""Import system parameters from YAML to VaultSpeed"""

import yaml
from typing import Dict, Any
from vaultspeed_sdk.client import Client, UserPasswordAuthentication
from vaultspeed_sdk.system import System
from auth import prompt_credentials, save_credentials


def apply_system_parameters(system: System, parameters_data: list):
    """Apply system parameters from YAML data"""
    
    # Get current system parameters
    current_params = system.parameters
    
    # Track statistics
    applied = 0
    skipped = 0
    failed = 0
    
    print("\n" + "="*60)
    print("APPLYING SYSTEM PARAMETERS")
    print("="*60 + "\n")
    
    for param_data in parameters_data:
        param_name = param_data.get('name', 'Unknown')
        param_value = param_data.get('value')
        overwrite_lock = param_data.get('overwrite_lock', False)
        
        try:
            # Check if parameter exists in the current system
            if param_name not in current_params:
                print(f"⚠️  Parameter: {param_name}")
                print(f"    ⚠️  Parameter not found in target system")
                skipped += 1
                continue
            
            param = current_params[param_name]
            
            # Check if the value is different
            if param.value == param_value and param.overwrite_lock == overwrite_lock:
                skipped += 1
                continue
            
            # Apply the value if overwrite_lock is True in the YAML
            if overwrite_lock:
                # Set the value
                param.value = param_value
                applied += 1
            else:
                # Reset to default (remove override)
                if param.overwrite_lock:
                    param.reset_value()
                    applied += 1
                else:
                    skipped += 1
            
        except Exception as e:
            print(f"❌ Parameter: {param_name}")
            print(f"    Target value: {param_value}")
            print(f"    ❌ Failed to update: {e}")
            failed += 1
    
    # Save all changes at once
    if applied > 0:
        print(f"\n💾 Saving {applied} parameter change(s)...")
        try:
            current_params.save()
            print("✓ Parameters saved successfully")
        except Exception as e:
            print(f"❌ Failed to save parameters: {e}")
            failed += applied
            applied = 0
    
    return applied, skipped, failed


def import_system_parameters_from_yaml(system: System, filename: str):
    """Import system parameters from YAML file"""
    # Read YAML file
    with open(filename, 'r', encoding='utf-8') as f:
        data = yaml.safe_load(f)
    
    parameters_data = data.get('system_parameters', [])
    
    if not parameters_data:
        print("No system parameters found in YAML file")
        return
    
    print(f"📖 Read {len(parameters_data)} system parameter(s) from {filename}")
    
    # Apply parameters
    applied, skipped, failed = apply_system_parameters(system, parameters_data)
    
    # Print summary
    print("\n" + "="*60)
    print("IMPORT SUMMARY")
    print("="*60)
    print(f"System Parameters:")
    print(f"  - Applied: {applied}")
    print(f"  - Skipped: {skipped}")
    print(f"  - Failed: {failed}")


def main():
    # Get credentials using the same authentication flow
    base_url, username, password, should_save, profile_name = prompt_credentials()
    
    # Initialize VaultSpeed SDK client
    print("\n🔄 Connecting to VaultSpeed...")
    auth = UserPasswordAuthentication(api_url=base_url, username=username, password=password)
    client = Client(base_url=base_url, auth=auth)
    system = System(client)
    print("✓ Connected successfully")
    
    if should_save:
        save_credentials(base_url, username, password, profile_name)
    
    # Import from YAML
    filename = input("\nEnter YAML filename to import (default: system_parameters.yaml): ").strip() or "system_parameters.yaml"
    
    print(f"\n📥 Importing system parameters from {filename}...")
    import_system_parameters_from_yaml(system, filename)
    
    print("\n✅ Import complete!")


if __name__ == "__main__":
    main()

