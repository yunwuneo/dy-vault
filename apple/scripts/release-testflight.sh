#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APPLE_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
REPO_ROOT="$(cd "$APPLE_DIR/.." && pwd)"

ENV_FILE="$APPLE_DIR/Config/TestFlight.local.env"
LOCAL_XCCONFIG="$APPLE_DIR/Config/Local.xcconfig"
BUILD_DIR="$APPLE_DIR/.build/release"
ARCHIVE_PATH="$BUILD_DIR/DyVault.xcarchive"
EXPORT_DIR="$BUILD_DIR/export"
EXPORT_OPTIONS_PLIST="$BUILD_DIR/ExportOptions.plist"
ARCHIVE_LOG="$BUILD_DIR/archive.log"
EXPORT_LOG="$BUILD_DIR/export.log"

VERSION_OVERRIDE=""
BUILD_OVERRIDE=""
INTERNAL_OVERRIDE=""
DRY_RUN="false"
RUN_TESTS="false"

usage() {
  cat <<'EOF'
Usage: release-testflight.sh [options]

Options:
  --version <X.Y.Z>   Override MARKETING_VERSION for this release
  --build <N>         Override CURRENT_PROJECT_VERSION (disables auto build numbering)
  --internal-only     Force testFlightInternalTestingOnly = true
  --external          Force testFlightInternalTestingOnly = false
  --dry-run           Archive and export .ipa locally without uploading to App Store Connect
  --test              Run DyVaultCore Swift tests before archiving
  -h, --help          Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --version)
      [[ $# -ge 2 ]] || { echo "Error: --version requires a value" >&2; exit 1; }
      VERSION_OVERRIDE="$2"
      shift 2
      ;;
    --build)
      [[ $# -ge 2 ]] || { echo "Error: --build requires a value" >&2; exit 1; }
      BUILD_OVERRIDE="$2"
      shift 2
      ;;
    --internal-only)
      INTERNAL_OVERRIDE="true"
      shift
      ;;
    --external)
      INTERNAL_OVERRIDE="false"
      shift
      ;;
    --dry-run)
      DRY_RUN="true"
      shift
      ;;
    --test)
      RUN_TESTS="true"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Error: Unknown option '$1'" >&2
      usage >&2
      exit 1
      ;;
  esac
done

if [[ ! -f "$ENV_FILE" ]]; then
  echo "Error: Missing $ENV_FILE" >&2
  echo "Copy $APPLE_DIR/Config/TestFlight.local.env.example to $ENV_FILE and fill in your values." >&2
  exit 1
fi

if [[ ! -f "$LOCAL_XCCONFIG" ]]; then
  echo "Error: Missing $LOCAL_XCCONFIG" >&2
  echo "Copy $APPLE_DIR/Config/Local.xcconfig.example to $LOCAL_XCCONFIG and configure signing." >&2
  exit 1
fi

# shellcheck disable=SC1090
source "$ENV_FILE"

TEAM_ID="${TEAM_ID:-}"
BUNDLE_ID="${BUNDLE_ID:-}"
DISPLAY_NAME="${DISPLAY_NAME:-dy-vault}"
AUTH_MODE="${AUTH_MODE:-api_key}"
ASC_KEY_ID="${ASC_KEY_ID:-}"
ASC_ISSUER_ID="${ASC_ISSUER_ID:-}"
ASC_KEY_PATH="${ASC_KEY_PATH:-}"
TESTFLIGHT_INTERNAL_ONLY="${TESTFLIGHT_INTERNAL_ONLY:-true}"
MANAGE_BUILD_NUMBER="${MANAGE_BUILD_NUMBER:-true}"
UPLOAD_SYMBOLS="${UPLOAD_SYMBOLS:-true}"

if [[ -n "$INTERNAL_OVERRIDE" ]]; then
  TESTFLIGHT_INTERNAL_ONLY="$INTERNAL_OVERRIDE"
fi

if [[ -n "$BUILD_OVERRIDE" ]]; then
  MANAGE_BUILD_NUMBER="false"
fi

# Expand leading ~ in ASC_KEY_PATH (xcodebuild does not expand ~)
ASC_KEY_PATH="${ASC_KEY_PATH/#\~/$HOME}"

# Pre-flight checks
command -v xcodegen >/dev/null 2>&1 || { echo "Error: xcodegen not found in PATH" >&2; exit 1; }
command -v xcodebuild >/dev/null 2>&1 || { echo "Error: xcodebuild not found in PATH" >&2; exit 1; }

[[ -n "$TEAM_ID" ]] || { echo "Error: TEAM_ID is empty in $ENV_FILE" >&2; exit 1; }
[[ -n "$BUNDLE_ID" ]] || { echo "Error: BUNDLE_ID is empty in $ENV_FILE" >&2; exit 1; }

if [[ "$AUTH_MODE" == "api_key" ]]; then
  [[ -n "$ASC_KEY_ID" ]] || { echo "Error: ASC_KEY_ID is empty in $ENV_FILE" >&2; exit 1; }
  [[ -n "$ASC_ISSUER_ID" ]] || { echo "Error: ASC_ISSUER_ID is empty in $ENV_FILE" >&2; exit 1; }
  [[ -n "$ASC_KEY_PATH" && -f "$ASC_KEY_PATH" ]] || { echo "Error: ASC_KEY_PATH does not exist: $ASC_KEY_PATH" >&2; exit 1; }
elif [[ "$AUTH_MODE" != "xcode_account" ]]; then
  echo "Error: Unsupported AUTH_MODE '$AUTH_MODE' (expected 'api_key' or 'xcode_account')" >&2
  exit 1
fi

PRIVACY_MANIFEST="$APPLE_DIR/Resources/PrivacyInfo.xcprivacy"
APP_ICON_1024="$APPLE_DIR/Resources/Assets.xcassets/AppIcon.appiconset/AppIcon-1024.png"
[[ -f "$PRIVACY_MANIFEST" ]] || { echo "Error: Missing $PRIVACY_MANIFEST" >&2; exit 1; }
[[ -f "$APP_ICON_1024" ]] || { echo "Error: Missing $APP_ICON_1024" >&2; exit 1; }

bool_to_plist() {
  if [[ "$1" == "true" ]]; then
    echo "<true/>"
  else
    echo "<false/>"
  fi
}

echo "==> Preparing release for $DISPLAY_NAME ($BUNDLE_ID), team $TEAM_ID"
echo "    Mode: $([[ "$DRY_RUN" == "true" ]] && echo "dry-run (local export)" || echo "upload to TestFlight")"
echo "    Auth: $AUTH_MODE | Internal only: $TESTFLIGHT_INTERNAL_ONLY | Auto build number: $MANAGE_BUILD_NUMBER"

if [[ "$RUN_TESTS" == "true" ]]; then
  echo "==> Running DyVaultCore tests..."
  swift test --package-path "$APPLE_DIR/Packages/DyVaultCore"
fi

mkdir -p "$BUILD_DIR"
rm -rf "$ARCHIVE_PATH" "$EXPORT_DIR"

echo "==> Regenerating Xcode project with XcodeGen..."
(cd "$APPLE_DIR" && xcodegen generate)

AUTH_ARGS=(-allowProvisioningUpdates)
if [[ "$AUTH_MODE" == "api_key" ]]; then
  AUTH_ARGS+=(
    -authenticationKeyPath "$ASC_KEY_PATH"
    -authenticationKeyID "$ASC_KEY_ID"
    -authenticationKeyIssuerID "$ASC_ISSUER_ID"
  )
fi

ARCHIVE_ARGS=(
  -project "$APPLE_DIR/DyVault.xcodeproj"
  -scheme DyVault
  -configuration Release
  -destination "generic/platform=iOS"
  -derivedDataPath "$BUILD_DIR/DerivedData"
  -archivePath "$ARCHIVE_PATH"
)

if [[ -n "$VERSION_OVERRIDE" ]]; then
  ARCHIVE_ARGS+=("MARKETING_VERSION=$VERSION_OVERRIDE")
fi
if [[ -n "$BUILD_OVERRIDE" ]]; then
  ARCHIVE_ARGS+=("CURRENT_PROJECT_VERSION=$BUILD_OVERRIDE")
fi

echo "==> Archiving iOS Release build (log: ${ARCHIVE_LOG#"$REPO_ROOT"/})..."
if ! xcodebuild archive "${ARCHIVE_ARGS[@]}" "${AUTH_ARGS[@]}" >"$ARCHIVE_LOG" 2>&1; then
  echo "Error: Archive failed. Last 60 lines of $ARCHIVE_LOG:" >&2
  tail -n 60 "$ARCHIVE_LOG" >&2
  exit 1
fi
echo "    Archive succeeded."

APP_BUNDLE="$(find "$ARCHIVE_PATH/Products/Applications" -maxdepth 1 -name '*.app' -print -quit)"
if [[ -z "$APP_BUNDLE" || ! -d "$APP_BUNDLE" ]]; then
  echo "Error: Could not locate .app bundle inside $ARCHIVE_PATH/Products/Applications" >&2
  exit 1
fi

if [[ ! -f "$APP_BUNDLE/PrivacyInfo.xcprivacy" ]]; then
  echo "Error: PrivacyInfo.xcprivacy is missing from archived app bundle: $APP_BUNDLE" >&2
  exit 1
fi

INFO_PLIST="$APP_BUNDLE/Info.plist"
RESOLVED_BUNDLE_ID="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$INFO_PLIST")"
RESOLVED_DISPLAY_NAME="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleDisplayName' "$INFO_PLIST")"
RESOLVED_VERSION="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$INFO_PLIST")"
RESOLVED_BUILD="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleVersion' "$INFO_PLIST")"

echo "==> Verified archive bundle: $(basename "$APP_BUNDLE")"
echo "    Bundle ID:    $RESOLVED_BUNDLE_ID"
echo "    Display Name: $RESOLVED_DISPLAY_NAME"
echo "    Version:      $RESOLVED_VERSION ($RESOLVED_BUILD)"
echo "    PrivacyInfo:  present"

DESTINATION="upload"
if [[ "$DRY_RUN" == "true" ]]; then
  DESTINATION="export"
fi

cat >"$EXPORT_OPTIONS_PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
	<key>destination</key>
	<string>${DESTINATION}</string>
	<key>method</key>
	<string>app-store-connect</string>
	<key>signingStyle</key>
	<string>automatic</string>
	<key>teamID</key>
	<string>${TEAM_ID}</string>
	<key>uploadSymbols</key>
	$(bool_to_plist "$UPLOAD_SYMBOLS")
	<key>manageAppVersionAndBuildNumber</key>
	$(bool_to_plist "$MANAGE_BUILD_NUMBER")
	<key>testFlightInternalTestingOnly</key>
	$(bool_to_plist "$TESTFLIGHT_INTERNAL_ONLY")
</dict>
</plist>
EOF

echo "==> Exporting archive (destination: $DESTINATION, log: ${EXPORT_LOG#"$REPO_ROOT"/})..."
if ! xcodebuild -exportArchive \
  -archivePath "$ARCHIVE_PATH" \
  -exportPath "$EXPORT_DIR" \
  -exportOptionsPlist "$EXPORT_OPTIONS_PLIST" \
  "${AUTH_ARGS[@]}" >"$EXPORT_LOG" 2>&1; then
  echo "Error: Export/Upload failed. Last 80 lines of $EXPORT_LOG:" >&2
  tail -n 80 "$EXPORT_LOG" >&2
  exit 1
fi

echo ""
echo "==> Done!"
echo "    App:           $RESOLVED_DISPLAY_NAME ($RESOLVED_BUNDLE_ID)"
echo "    Archive Ver:   $RESOLVED_VERSION ($RESOLVED_BUILD)"
echo "    Destination:   $DESTINATION"
echo "    Internal Only: $TESTFLIGHT_INTERNAL_ONLY"
if [[ "$DRY_RUN" == "true" ]]; then
  echo "    Export Dir:    ${EXPORT_DIR#"$REPO_ROOT"/}"
else
  echo "    TestFlight:    https://appstoreconnect.apple.com/apps"
fi
