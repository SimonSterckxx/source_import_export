# VaultSpeed Import/Export Tool

A comprehensive CLI tool for exporting and importing VaultSpeed projects, sources, and configurations using the VaultSpeed SDK.

## Features

- **Full Project Export**: Export entire projects including all sources, parameters, and configurations
- **Single Source Export**: Export individual sources with all their metadata
- **Smart Import**: Import projects and sources from YAML files with intelligent duplicate handling
- **Database Link Management**: Export and import database connection configurations
- **System Parameters**: Manage system-level VaultSpeed parameters
- **Secure Credential Storage**: Encrypted storage of VaultSpeed credentials with profile support
- **Manual Intervention Support**: Pause and retry mechanism for issues that require UI fixes
- **Comprehensive Logging**: Detailed progress tracking with verbose mode option

## Prerequisites

- Python 3.8 or higher
- VaultSpeed instance with API access
- Valid VaultSpeed credentials

## Installation

1. Clone or download this repository

2. Create a virtual environment (recommended):
   ```bash
   python3 -m venv venv
   source venv/bin/activate  # On Windows: venv\Scripts\activate
   ```

3. Fill in [pip.conf](pip.conf) credentials and move it into the venv folder

4. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

## Quick Start

### Running the CLI

Use the entry point script:

```bash
python vaultspeed-cli.py
```

The CLI will guide you through:
1. Authentication (with saved profile support)
2. Choosing an operation (export/import)
3. Selecting projects/sources
4. Executing the operation

### Export Operations

#### Export Full Project
```bash
python vaultspeed-cli.py
# Select option 1, then choose your project and release selection
```

This exports:
- Project metadata (name, description)
- All project parameters
- All sources in the project
- Source parameters and configurations
- Database links
- Object and attribute metadata
- Selected release(s) with signature objects
- Hub and satellite configurations
- Relationships (foreign keys)
- Object splits

**Release Selection Options:**
- **last** (default): Export only the most recent release
- **all**: Export all releases from the source
- **Specific number** (e.g., `1`, `3`): Export only that specific release

Output: `project_<project_name>.yaml`

#### Export Single Source
```bash
python vaultspeed-cli.py
# Select option 2, then choose your project, source, and release selection
```

This exports:
- Project name and description only (no parameters)
- Single source with all metadata
- All configurations for that source
- Selected release(s) based on your choice

**Release Selection Options:**
- **last** (default): Export only the most recent release
- **all**: Export all releases from the source
- **Specific number** (e.g., `1`, `3`): Export only that specific release

Output: `source_<source_name>.yaml`

### Import Operations

```bash
python vaultspeed-cli.py
# Select option 3, then provide YAML filename
```

The import process:
1. Reads and validates the YAML file
2. Creates or updates the project (if project section exists)
3. Applies project parameters
4. Creates or updates sources
5. Applies source configurations
6. Creates releases
7. Configures signature objects, splits, and relationships
8. **Pauses if manual intervention is needed** (e.g., relationship issues)
9. Locks releases

#### Manual Intervention Workflow

If the release model cannot be saved automatically (e.g., due to SDK limitations with relationships):

```
❌ Could not save release model: <error>

⚠️  MANUAL INTERVENTION REQUIRED
    The release model could not be saved automatically.
    Please fix the issue manually in the VaultSpeed UI.
    Once fixed, press Enter to retry saving the release.

Press Enter to retry...
```

1. Keep the script running
2. Open VaultSpeed UI
3. Navigate to the source release
4. Fix the issue manually
5. Return to the terminal
6. Press Enter
7. Script retries and continues with remaining steps

## Using as a Python Package

You can also import and use the modules programmatically:

```python
from src.vaultspeed_tools.auth import prompt_credentials
from src.vaultspeed_tools.exporters import export_project_and_sources_to_yaml
from src.vaultspeed_tools.importers import import_project, import_sources
from vaultspeed_sdk.client import Client, UserPasswordAuthentication

# Authenticate
base_url, username, password, _, _ = prompt_credentials()
auth = UserPasswordAuthentication(api_url=base_url, username=username, password=password)
client = Client(base_url=base_url, auth=auth)

# Export a project
from vaultspeed_sdk.project import get_projects
from vaultspeed_sdk.source.source import get_sources

projects = get_projects(client)
project = projects[0]
sources = get_sources(client, project.identifier)

# Export with default (last release only)
export_project_and_sources_to_yaml(project, sources, "my_export.yaml")

# Export all releases
export_project_and_sources_to_yaml(project, sources, "my_export_all.yaml", release_selection='all')

# Export specific release (e.g., release #3)
export_project_and_sources_to_yaml(project, sources, "my_export_r3.yaml", release_selection='3')

# Import a project
from vaultspeed_sdk.system import System
system = System(client)
imported_project = import_project(client, "my_export.yaml")
import_sources(client, "my_export.yaml", target_project=imported_project, system=system)
```

## YAML File Structure

### Full Project Export
```yaml
project:
  name: "Project Name"
  description: "Project Description"
  parameters:
    - name: "PARAMETER_NAME"
      value: "value"
      # ... more parameter fields

sources:
  - source_name: "SOURCE_NAME"
    short_name: "SRCNAME"
    # ... source metadata
    parameters:
      - parameter_name: "SOURCE_PARAMETER"
        parameter_value: "value"
    releases:
      - number: 1.0
        comment: "Release comment"
        signature_objects:
          - name: "TABLE_NAME"
            object_type: "Hub and Satellite"
            attributes:
              - name: "COLUMN_NAME"
                primary_key: true
            relationships:
              - name: "FK_NAME"
                ref_object_name: "REF_TABLE"
```

### Single Source Export
```yaml
project:
  name: "Project Name"
  description: "Project Description"
  # No parameters section

sources:
  - source_name: "SOURCE_NAME"
    # ... full source configuration
```

## Configuration Files

### Credential Storage
Credentials are encrypted and stored in:
- `vaultspeed_credentials.enc` - Encrypted credential file
- Multiple profiles supported (dev, prod, etc.)

The tool uses `cryptography.fernet` for encryption. Each profile stores:
- API URL
- Username
- Password (encrypted)

### Configuration Directory
The `config/` directory contains:
- `database_links.yaml` - Exported database links
- `system_parameters.yaml` - Exported system parameters
- `source_*.yaml` - Individual source exports
- `project_*.yaml` - Full project exports

## Important Features

### Case-Insensitive Matching
The import process handles object and attribute name matching in a case-insensitive manner, allowing imports even when VaultSpeed parameters change the casing of names.

### Smart Relationship Handling
- Exports all relationships (foreign keys) from the source
- Detects and skips duplicate relationships during import
- Handles split objects with `auto_sync_referencing_constraints` correctly
- Only creates custom relationships on splits when necessary

### Attribute Key Management
- Properly sets primary keys, business keys, and foreign keys
- Applies attribute properties (nullable, selected) to both regular and split objects
- Prevents duplicate key constraints

### Release Management
- Creates releases with proper sequencing
- Applies object splits before saving (when release is editable)
- Saves model before applying hub types and satellite splits
- Locks releases as the final step

## Logging Control

Set the `VERBOSE` flag in the source files to control output verbosity:

**In `src/vaultspeed_tools/exporters/sources.py`:**
```python
VERBOSE = False  # Shows only final summaries
VERBOSE = True   # Shows detailed progress
```

**In `src/vaultspeed_tools/importers/sources.py`:**
```python
VERBOSE = False  # Shows only final summaries
VERBOSE = True   # Shows detailed progress
```

## Common Use Cases

### Migrate Source Between Environments
1. Export source from DEV:
   ```bash
   python vaultspeed-cli.py  # Select export single source
   ```
2. Import to PROD:
   ```bash
   python vaultspeed-cli.py  # Select import, provide YAML file
   ```

### Backup Project Configuration
```bash
python vaultspeed-cli.py  # Export full project
# Save the generated YAML file for backup
```

### Clone Project
1. Export project
2. Edit YAML file (change project name)
3. Import to create new project

### Update Source Configuration
1. Export current source
2. Modify YAML file
3. Import (will update existing source)

## Troubleshooting

### Import Fails with "Unresolved Issues"
This usually means:
- Missing primary key constraints
- Duplicate foreign keys
- Invalid relationships

The script will pause for manual intervention. Fix in the UI and press Enter to retry.

### Source Not Found During Import
- If importing a single source, the script will prompt you to select a target project
- If project name in YAML matches existing project, it will use that project
- Otherwise, you'll be asked to select or create a project

### Database Link Errors
- Ensure database links exist before importing sources
- Database link names must match exactly between source and YAML
- Check that the database link is properly configured

### Parameter Dependencies
- Some parameters depend on others
- The import process tracks skipped parameters in CSV files
- Review `skipped_parameters_*.csv` for parameters that need manual configuration

## Module Reference

### Authentication (`src.vaultspeed_tools.auth`)
- `prompt_credentials()` - Interactive credential prompt with profile selection
- `save_credentials()` - Save credentials to encrypted storage
- `list_profiles()` - Display all saved profiles
- `delete_profile()` - Remove a specific profile
- `delete_all_credentials()` - Clear all saved credentials

### Exporters (`src.vaultspeed_tools.exporters`)
- `sources.export_project_and_sources_to_yaml()` - Export project and sources
- `dblinks.export_database_links_to_yaml()` - Export database connections
- `system_parameters.export_system_parameters_to_yaml()` - Export system config

### Importers (`src.vaultspeed_tools.importers`)
- `sources.import_project()` - Create or update a project
- `sources.import_sources()` - Import sources into a project
- `dblinks.import_database_links_from_yaml()` - Import database connections
- `system_parameters.import_system_parameters_from_yaml()` - Import system config

### Utilities (`src.vaultspeed_tools.utils`)
- `delete_project.delete_project_interactive()` - Safely delete projects with confirmation

## Security Notes

- Credentials are encrypted using the `cryptography` library
- Encryption key stored in `vaultspeed_key.key` with 600 permissions
- Never commit `vaultspeed_credentials.enc` or `vaultspeed_key.key` to version control
- YAML files may contain sensitive configuration data - handle with care

## Dependencies

Core dependencies (see `requirements.txt`):
- `vaultspeed-sdk` - VaultSpeed API SDK
- `PyYAML` - YAML file handling
- `cryptography` - Credential encryption
- `requests` - HTTP client
- `tqdm` - Progress bars

## For More Information

- See `QUICKSTART.md` for a step-by-step getting started guide
- Check `config/README.md` for configuration file documentation

## Version History

### Current Version
- Modular package structure with clean separation of concerns
- Full project and source export/import
- Relationship management with split object support
- Manual intervention support for SDK limitations
- Case-insensitive object matching
- Comprehensive attribute and key management
- Release locking and model saving
- Multi-profile credential management


