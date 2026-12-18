[app]

# (str) Title of your application
title = PR.SOCIAL Studio

# (str) Package name
package.name = prsocialstudio

# (str) Package domain (needed for android/ios packaging)
package.domain = org.prsocial

# (str) Source code where the main.py live
source.dir = .

# (list) Source files to include (let empty to include all the files)
source.include_exts = py,png,jpg,kv,atlas,json

# (list) List of inclusions using pattern matching
source.include_patterns = blacklist_targets.json

# (list) Source files to exclude (let empty to not exclude anything)
source.exclude_exts = spec,pyc,pyo,md,yml,yaml,bat,sh

# (list) List of directory to exclude (let empty to not exclude anything)
source.exclude_dirs = .git,.github,.buildozer,bin,__pycache__,venv,.venv

# (str) Application versioning (method 1)
version = 0.1.0

# (list) Application requirements
# Note: instagrapi / pydantic can be heavy or fail to compile on p4a;
# keep core runtime deps here and add instagrapi only if your p4a recipe/wheel resolves.
requirements = python3,kivy,requests,urllib3,certifi,charset-normalizer,idna

# (str) Custom source folders for requirements
# requirements.source.kivy =

# (str) Presplash of the application
# presplash.filename = %(source.dir)s/data/presplash.png

# (str) Icon of the application
# icon.filename = %(source.dir)s/data/icon.png

# (list) Supported orientations (landscape, sensorLandscape, portrait or all)
orientation = portrait

# (bool) Indicate if the application should be fullscreen or not
fullscreen = 0

# (string) Presplash background color (for android)
# android.presplash_color = #FFFFFF

# (string) Window background color (for android)
# android.window_background_color = #000000

# (list) Permissions
android.permissions = INTERNET,ACCESS_NETWORK_STATE,READ_EXTERNAL_STORAGE,WRITE_EXTERNAL_STORAGE

# (int) Target Android API, should be as high as possible.
android.api = 34

# (int) Minimum API your APK will support.
android.minapi = 21

# (int) Android SDK version to use
android.sdk = 34

# (str) Android NDK version to use
android.ndk = 25b

# (str) Android build tools version to use
android.build_tools_version = 34.0.0

# (bool) Use --private data storage (True) or --dir public storage (False)
android.private_storage = True

# (str) Android entry point, default is ok for Kivy-based app
# android.entrypoint = org.kivy.android.PythonActivity

# (list) Full names of android java classes to add to main activity
# android.add_java_files =

# (list) Android app dependencies (aar or gradle)
# android.gradle_dependencies =

# (bool) MBA: use AndroidX support libraries (True recommended for API 31+)
android.enable_androidx = True

# (list) The Android archs to build for, choices: armeabi-v7a, arm64-v8a, x86, x86_64
android.archs = arm64-v8a, armeabi-v7a

# (bool) enables Android auto backup feature (Android API >=23)
android.allow_backup = True

# (str) XML file for custom backup rules (see android.allow_backup)
# android.backup_rules =

# (str) If you need to fair/custom manifest additions
# android.manifest_placeholders =

# (bool) skip source compilation for .py files
android.no-byte-compile-python = False

# (str) The format used to package the APK (aab or apk)
android.release_artifact = apk
android.debug_artifact = apk

# (str) python-for-android branch to use
p4a.branch = master

# (bool) accept SDK license automatically (used by buildozer)
android.accept_sdk_license = True

# (str) OUISTITI: extra args for p4a
# p4a.extra_args =

[buildozer]

# (int) Log level (0 = error only, 1 = info, 2 = debug (with command output))
log_level = 2

# (int) Display warning if run as root (0 = no, 1 = yes)
warn_on_root = 1

# (str) Path to build artifact storage, absolute or relative to spec file
# build_dir = ./.buildozer

# (str) Path to build output (i.e. bin/.apk) storage
# bin_dir = ./bin
