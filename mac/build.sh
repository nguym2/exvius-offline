#!/bin/sh
cd "$(dirname "$0")" && clang -O1 -g -fobjc-arc -Wall -Wno-misleading-indentation -Wno-deprecated-declarations -Wno-unused-function -framework Cocoa -framework WebKit -framework OpenGL -framework AudioToolbox -framework CoreImage -framework ImageIO -o loader loader.c window.m text.m stream.m && rm -rf loader.dSYM
