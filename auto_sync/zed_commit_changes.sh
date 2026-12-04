#!/bin/zsh

cd `dirname "$0"`

cp $HOME/.config/zed/settings.json ../zed
cp $HOME/.config/zed/keymap.json ../zed
cp $HOME/.config/zed/tasks.json ../zed
mkdir -p ../zed/scripts
rsync -a --delete $HOME/.config/zed/scripts/ ../zed/scripts/

git add --all
git commit -m "Sync zed configs"
git push
