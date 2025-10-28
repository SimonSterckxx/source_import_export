#!/usr/bin/env python3
"""Export system parameters from VaultSpeed to a YAML file"""

import yaml
from typing import Dict, Any
from vaultspeed_sdk.client import Client, UserPasswordAuthentication
from vaultspeed_sdk.system import System
from auth import prompt_credentials, save_credentials


def export_system_parameters_to_yaml(system: System, filename: str):
    """Export all system parameters to a YAML file"""
    parameters = system.parameters
    
    if not parameters:
        print("No system parameters found")
        return
    
    export_data = {
        'system_parameters': []
    }
    
    total_params = 0
    changed_params = 0
    
    for param in parameters.values():
        print(f"  ⚙️  Processing: {param.name} = {param.value}")
        
        param_data: Dict[str, Any] = {
            'name': param.name,
            'value': param.value,
            'overwrite_lock': param.overwrite_lock,
            'manual_flag': param.manual_flag,
            'description': param.description,
            'level': param.level.value if hasattr(param.level, 'value') else str(param.level),
            'value_type': param.value_type,
            'type': param.type,
        }
        
        export_data['system_parameters'].append(param_data)
        total_params += 1
        
        # Count parameters that have been modified from defaults
        if param.overwrite_lock:
            changed_params += 1
    
    # Write to YAML file
    with open(filename, 'w', encoding='utf-8') as f:
        yaml.dump(export_data, f, default_flow_style=False, sort_keys=False, allow_unicode=True)
    
    print(f"\n✓ Exported to {filename}:")
    print(f"  - {total_params} parameter(s) ({changed_params} modified from defaults)")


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
    
    # Export system parameters
    print(f"\n⏳ Fetching system parameters...")
    filename = "system_parameters.yaml"
    print(f"\n📝 Exporting system parameters...")
    export_system_parameters_to_yaml(system, filename)
    
    print("\n✅ Export complete!")


if __name__ == "__main__":
    main()

