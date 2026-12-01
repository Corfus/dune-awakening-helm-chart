{{/* Player passwords belong in the credentials Secret, never a ConfigMap. */}}
{{- define "dune.validateCredentials" -}}
{{- if .Values.world.serverLoginPassword -}}
{{- fail "Move world.serverLoginPassword to the server-login-password key in credentials.existingSecret; see README.md" -}}
{{- end -}}
{{- end -}}

{{/* Preserve each map's upstream memory limit when overriding CPU or requests. */}}
{{- define "dune.mapResources" -}}
{{- $defaults := dict "limits" (dict "memory" .memory) -}}
{{- $overrides := index .root.Values.world.mapResources .map | default dict -}}
{{- toYaml (mergeOverwrite $defaults (deepCopy $overrides)) -}}
{{- end -}}

{{/* The advertised build revision is the numeric prefix of the game image tag. */}}
{{- define "dune.gameRevision" -}}
{{- $version := required "images.game.version is required" .Values.images.game.version -}}
{{- if not (regexMatch "^[1-9][0-9]*-[A-Za-z0-9_][A-Za-z0-9_.-]*$" $version) -}}
{{- fail "images.game.version must begin with a positive numeric build revision followed by a hyphen (for example 2194562-0-shipping)" -}}
{{- end -}}
{{- regexFind "^[0-9]+" $version | int64 -}}
{{- end -}}
