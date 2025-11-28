"""
Authentication module for VaultSpeed signature scripts.
Supports multiple user profiles with encrypted storage.
"""
import os
import json
import getpass
from pathlib import Path
from typing import Dict, Any, Optional, Tuple, List
from cryptography.fernet import Fernet

# Credentials storage
SCRIPT_DIR = Path(__file__).parent
CRED_FILE = SCRIPT_DIR / "vaultspeed_credentials.enc"
KEY_FILE = SCRIPT_DIR / "vaultspeed_key.key"


def _ensure_key() -> bytes:
    """Ensure encryption key exists, create if needed."""
    if KEY_FILE.exists():
        return KEY_FILE.read_bytes()
    key = Fernet.generate_key()
    KEY_FILE.write_bytes(key)
    os.chmod(KEY_FILE, 0o600)
    return key


def _encrypt_payload(payload: Dict[str, Any]) -> None:
    """Encrypt and save credentials to disk."""
    key = _ensure_key()
    cipher = Fernet(key)
    data = json.dumps(payload).encode("utf-8")
    encrypted_token = cipher.encrypt(data)
    CRED_FILE.write_bytes(encrypted_token)
    os.chmod(CRED_FILE, 0o600)


def _decrypt_payload() -> Optional[Dict[str, Any]]:
    """Decrypt and load credentials from disk."""
    if not CRED_FILE.exists():
        return None
    try:
        key = _ensure_key()
        cipher = Fernet(key)
        encrypted_token = CRED_FILE.read_bytes()
        decrypted_data = cipher.decrypt(encrypted_token)
        return json.loads(decrypted_data.decode("utf-8"))
    except Exception:
        return None


def _load_profiles() -> Dict[str, Dict[str, str]]:
    """Load all user profiles from encrypted storage."""
    data = _decrypt_payload()
    if not data or "profiles" not in data:
        return {}
    return data.get("profiles", {})


def _save_profiles(profiles: Dict[str, Dict[str, str]]) -> None:
    """Save all user profiles to encrypted storage."""
    _encrypt_payload({"profiles": profiles})


def _list_profiles() -> List[str]:
    """Get list of profile names."""
    profiles = _load_profiles()
    return list(profiles.keys())


def _select_profile() -> Optional[Tuple[str, str, str, str]]:
    """
    Let user select from existing profiles.
    
    Returns:
        tuple: (profile_name, base_url, username, password) or None
    """
    profiles = _load_profiles()
    if not profiles:
        return None
    
    profile_names = list(profiles.keys())
    print(f"\n✓ Found {len(profile_names)} saved profile(s):")
    for i, name in enumerate(profile_names, 1):
        profile = profiles[name]
        print(f"  {i}. {name} ({profile.get('username', 'N/A')} @ {profile.get('base_url', 'N/A')})")
    
    print(f"  {len(profile_names) + 1}. Enter new credentials")
    
    try:
        choice = int(input(f"\nSelect profile (1-{len(profile_names) + 1}): ").strip())
        if 1 <= choice <= len(profile_names):
            profile_name = profile_names[choice - 1]
            profile = profiles[profile_name]
            return (
                profile_name,
                profile.get("base_url", "https://training-eu.vaultspeed.com/api"),
                profile.get("username", ""),
                profile.get("password", "")
            )
    except (ValueError, IndexError):
        pass
    
    return None


def prompt_credentials(force_new: bool = False) -> Tuple[str, str, str, bool, Optional[str]]:
    """
    Prompt user for VaultSpeed credentials or load from encrypted storage.
    
    Args:
        force_new: If True, ignore stored credentials and prompt for new ones
    
    Returns:
        tuple: (base_url, username, password, should_save, profile_name)
    """
    selected_profile = None
    
    # Try to select existing profile first
    if not force_new:
        result = _select_profile()
        if result:
            profile_name, base_url, username, password = result
            if username and password and base_url:
                return base_url, username, password, False, profile_name
    
    # Prompt for new credentials
    print("\n🔐 Enter VaultSpeed Credentials")
    print("=" * 40)
    
    api_url = os.environ.get('VAULTSPEED_API_URL') or input("API URL [https://training-eu.vaultspeed.com/api]: ").strip() or "https://training-eu.vaultspeed.com/api"
    username = os.environ.get('VAULTSPEED_USERNAME') or input("Username: ").strip()
    password = os.environ.get('VAULTSPEED_PASSWORD') or getpass.getpass("Password: ")
    
    should_save = False
    profile_name = None
    
    if not os.environ.get('VAULTSPEED_PASSWORD'):
        save_ans = input("\nSave these credentials? [Y/n]: ").strip().lower()
        should_save = (save_ans == "" or save_ans == "y")
        
        if should_save:
            # Ask for profile name
            default_name = username.split('@')[0] if '@' in username else username
            profile_name = input(f"Profile name [{default_name}]: ").strip() or default_name
    
    return api_url, username, password, should_save, profile_name


def save_credentials(base_url: str, username: str, password: str, profile_name: Optional[str] = None) -> None:
    """
    Save credentials to encrypted storage under a profile name.
    
    Args:
        base_url: VaultSpeed API URL
        username: Username
        password: Password
        profile_name: Profile name (defaults to username if not provided)
    """
    if not profile_name:
        profile_name = username.split('@')[0] if '@' in username else username
    
    profiles = _load_profiles()
    profiles[profile_name] = {
        "base_url": base_url,
        "username": username,
        "password": password
    }
    _save_profiles(profiles)
    print(f"✓ Credentials saved as profile '{profile_name}'")


def delete_profile(profile_name: str) -> bool:
    """
    Delete a specific profile.
    
    Args:
        profile_name: Name of profile to delete
    
    Returns:
        bool: True if deleted, False if not found
    """
    profiles = _load_profiles()
    if profile_name in profiles:
        del profiles[profile_name]
        _save_profiles(profiles)
        print(f"✓ Profile '{profile_name}' deleted")
        return True
    return False


def delete_all_credentials() -> None:
    """Delete all stored credentials and encryption key."""
    if CRED_FILE.exists():
        CRED_FILE.unlink()
        print("✓ All credentials deleted")
    if KEY_FILE.exists():
        KEY_FILE.unlink()
        print("✓ Encryption key deleted")


def list_profiles() -> None:
    """Display all saved profiles."""
    profiles = _load_profiles()
    if not profiles:
        print("\nℹ️  No saved profiles")
        return
    
    print(f"\n📋 Saved Profiles ({len(profiles)}):")
    for name, profile in profiles.items():
        print(f"  • {name}")
        print(f"    Username: {profile.get('username', 'N/A')}")
        print(f"    URL: {profile.get('base_url', 'N/A')}")
        print()

