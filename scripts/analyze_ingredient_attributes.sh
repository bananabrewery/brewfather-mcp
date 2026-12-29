#!/bin/bash
# Modified by Banana Brewery from brewfather/brewfather-mcp. See NOTICE.
# Run from the repository root after capturing responses locally.
set -euo pipefail
shopt -s nullglob
umask 077

files=(debug/*.json)
if (( ${#files[@]} == 0 )); then
    echo "No JSON captures found in debug/." >&2
    exit 1
fi
command -v jq >/dev/null || { echo "Install jq first." >&2; exit 1; }

output=debug/ingredient_attributes_analysis.txt
temp=$(mktemp debug/analysis.XXXXXXXX)
trap 'rm -f "$temp"' EXIT

# Inspect every row, including later pages and batch-local additions. Only
# print key names. A malformed capture must not replace a previous report.
jq -r '
    def items: if type == "array" then .[] else . end | objects;
    def attributes($label): items | "\($label)\t\(keys | join(", "))";
    (input_filename | split("/") | last) as $file |
    if $file | startswith("inventory_") then
        attributes($file | capture("^inventory_(?<kind>[a-z]+)").kind)
    else
        items |
        (.recipe // .) as $recipe |
        ("fermentables","hops","yeasts","miscs") as $kind |
        ("batch" + ($kind[:1] | ascii_upcase) + $kind[1:]) as $batch |
        ($recipe[$kind] | attributes("recipe." + $kind)),
        (.[$batch] | attributes($batch)),
        (.[$batch + "Local"] | attributes($batch + "Local"))
    end
' "${files[@]}" | LC_ALL=C sort | uniq -c | sort -nr > "$temp"
mv "$temp" "$output"
echo "Ingredient attribute counts saved to $output"
