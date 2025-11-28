# Quick Start Guide

## Installation

1. **Clone/Download the project**
   ```bash
   cd source_import_export
   ```

2. **Set up Python virtual environment**
   ```bash
   python3 -m venv venv
   source venv/bin/activate  
   # On Windows: venv\Scripts\activate
   ```

3. **Fill in [pip.conf](pip.conf) credentials and move it into the venv folder**

4. **Install dependencies**
   ```bash
   pip install -r requirements.txt
   ```

## First Time Setup

1. **Run the vaultspeed CLI**
   ```bash
   python vaultspeed-cli.py
   ```

2. **Login to VaultSpeed**
   - Enter your VaultSpeed URL (e.g., `https://app.vaultspeed.com/api`)
   **NOTE**: Don't forget the /api at the end
   - Enter your username
   - Enter your password
   - Choose to save credentials (recommended for frequent use)
   - Provide a profile name (e.g., "dev", "prod", "default")

## Common Operations

### Export a Full Project

```bash
python vaultspeed-cli.py
```

1. Select option `1` (Export full project)
2. Choose your project from the list
3. Wait for export to complete
4. Find your export: `project_<project_name>.yaml`

**What's exported:**
- Project metadata and parameters
- All sources with configurations
- Database links
- Object metadata and relationships
- Releases with complete configurations

### Export a Single Source

```bash
python vaultspeed-cli.py
```

1. Select option `2` (Export single source)
2. Choose the project containing your source
3. Choose the source
4. Wait for export to complete
5. Find your export: `source_<source_name>.yaml`

**What's exported:**
- Project name and description (no parameters)
- Single source with all metadata
- All configurations for that source

### Import from YAML

```bash
python vaultspeed-cli.py
```

1. Select option `3` (Import from YAML file)
2. Enter the YAML filename (e.g., `source_mysource.yaml`)
3. The script will:
   - Read and validate the YAML
   - Show what will be imported
   - Prompt you to select a target project (if needed)
   - Create/update the configuration
   - **Pause if manual intervention is needed**

4. If you see the manual intervention prompt:
   ```
   ⚠️  MANUAL INTERVENTION REQUIRED
       Please fix the issue manually in the VaultSpeed UI.
       Once fixed, press Enter to retry saving the release.
   ```
   - Open VaultSpeed UI in your browser
   - Navigate to the source/release
   - Fix the issue (e.g., remove duplicate relationships)
   - Return to terminal and press Enter
   - Script will retry and continue

## Working with Saved Profiles

After saving credentials once, future logins are easier:

```bash
python vaultspeed-cli.py
```

1. When prompted, choose option `2` (Use saved profile)
2. Select your profile (e.g., "dev", "prod")
3. Enter the password to decrypt credentials
4. You're logged in!

## Tips

### Environment Management

Keep different profiles for different environments:
- Profile "dev" → Development VaultSpeed instance
- Profile "prod" → Production VaultSpeed instance
- Profile "test" → Test VaultSpeed instance

### Backup Strategy

Export projects regularly:
```bash
python vaultspeed-cli.py
# Export full project
# Save YAML files to backup location
```

### Migration Workflow

1. **Export from source environment:**
   ```bash
   python vaultspeed-cli.py 
   # Login to DEV, export source
   ```

2. **Import to target environment:**
   ```bash
   python vaultspeed-cli.py  
   # Login to PROD, import YAML
   ```


## Getting Help

1. Check error messages carefully
2. Set `VERBOSE = True` in scripts for detailed logging
3. Review generated `skipped_parameters_*.csv` files
4. Consult the full README.md

## Clean Exit

To exit the CLI at any time:
- Select option `4` (Exit)
- Or press `Ctrl+C` to interrupt
