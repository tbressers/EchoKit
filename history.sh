#!/bin/bash
# history.sh — toont de laatste EchoKit gesprekken (tekst only)

CONTAINER="echokit"
LINES="${1:-200}"  # standaard laatste 200 log-regels, of geef zelf een getal mee

docker logs "$CONTAINER" 2>&1 \
| grep -E "asr result:|processing TTS request:" \
| sed 's/.*asr result: */\n🎤 Jij: /' \
| sed 's/.*processing TTS request: */🔊 EchoKit: /' \
| grep -v "^$" \
| grep -v "Even opzoeken\.\.\." \
| python3 -c "
import sys, re

lines = sys.stdin.readlines()
output = []
current_role = None
current_text = []

for line in lines:
    line = line.rstrip()
    if line.startswith('🎤 Jij:'):
        # Sla vorige EchoKit-beurt op
        if current_role == 'echokit' and current_text:
            combined = ' '.join(current_text)
            # Verwijder markdown bold/italic voor leesbaarheid
            combined = re.sub(r'\*+([^*]+)\*+', r'\1', combined)
            output.append(f'🔊 EchoKit: {combined}')
        current_role = 'jij'
        current_text = []
        text = line[len('🎤 Jij:'):].strip()
        if text:
            output.append(f'🎤 Jij: {text}')
    elif line.startswith('🔊 EchoKit:'):
        if current_role == 'jij':
            current_role = 'echokit'
            current_text = []
        text = line[len('🔊 EchoKit:'):].strip()
        if text:
            current_text.append(text)

# Laatste EchoKit-beurt
if current_role == 'echokit' and current_text:
    combined = ' '.join(current_text)
    combined = re.sub(r'\*+([^*]+)\*+', r'\1', combined)
    output.append(f'🔊 EchoKit: {combined}')

# Toon alleen de laatste N beurten (standaard alles)
print()
for line in output:
    print(line)
print()
" \
| tail -n "${LINES}"
