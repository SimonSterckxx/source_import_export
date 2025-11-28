"""Configuration module README"""

# Configuration Files

This directory contains YAML configuration files for VaultSpeed Tools.

## File Types

### Database Links (`database_links.yaml`)
Configuration for database connections.

### Sources (`source_*.yaml`)
Source definitions with metadata and configurations.

### System Parameters (`system_parameters.yaml`)
System-level parameter configurations.

## Security Note

⚠️ **Never commit files containing sensitive credentials to version control!**

These files are automatically ignored by `.gitignore` except for `example_*.yaml` files.

## Usage

1. Copy an example file:
   ```bash
   cp config/example_database_links.yaml config/database_links.yaml
   ```

2. Edit with your actual values:
   ```bash
   vim config/database_links.yaml
   ```

3. Use with VaultSpeed Tools:
   ```bash
   vaultspeed-cli
   ```

## File Format

All configuration files use YAML format. See individual example files for structure.

