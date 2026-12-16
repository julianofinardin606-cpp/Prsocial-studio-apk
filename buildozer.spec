[app]

title = PR.SOCIAL Studio
package.name = prsocialstudio
package.domain = org.gabimaru

source.dir = .
source.include_exts = py,png,jpg,kv,atlas,json

version = 0.1

requirements = python3,kivy,requests,urllib3,certifi,charset-normalizer,idna,instagrapi

orientation = portrait
fullscreen = 0

android.permissions = INTERNET
android.api = 33
android.minapi = 21
android.accept_sdk_license = True

[buildozer]

log_level = 2
warn_on_root = 1