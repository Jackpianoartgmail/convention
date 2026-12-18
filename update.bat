@echo off
cd /d "C:\Users\Jack\Desktop\ActiveProjects\CaptionX\CAPTION_X\CX2"
git fetch origin --prune
for /f "delims=" %%b in ('git for-each-ref --sort=-committerdate --format="%%(refname:short)" refs/remotes/origin') do (
    set "LATEST=%%b"
    goto :have
)
:have
echo Updating to %LATEST%
git reset --hard %LATEST%
echo Done.
pause