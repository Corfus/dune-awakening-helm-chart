# Dune: Awakening server on Kubernetes

Install, configure and operate a Dune: Awakening server with Helm or Argo CD.
Based on [Funcom's official self-hosted server package](https://duneawakening.com/self-hosted-servers/),
with operator deployment definitions adapted from
[dune-dedicated-server-manager](https://github.com/adainrivers/dune-dedicated-server-manager/blob/307ae52df028898bdf73a3ead1aef4b8927a8e6d/crates/dune-manager-core/src/orchestration/ubuntu_ssh_setup/operator_yaml.rs).
Original project code is licensed under the [MIT License](LICENSE).
See [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md) for third-party licensing.

Use a local checkout of this repository for the commands below. Published GitHub
releases also provide a packaged chart; see [Installing a release](#installing-a-release).

## Prerequisites

- Helm 3, cert-manager, and a configured storage class. Set `storage.class` to
  the storage class available in your cluster.
- An amd64 node with AVX2. Set `nodeSelector` to restrict workloads to suitable
  nodes; the default `{}` does not pin them to a node.
- Registry access on every node running operators or game workloads. Publish the
  required images to your own registry and set `images.registry` to its path.
- Reachable node IP and free UDP ports 7777–7810 and TCP NodePort 31982. The
  bootstrap Job advertises its node's `status.hostIP`; NAT requires forwarding
  and a player-reachable advertised address.

Only one installation is supported per cluster: Funcom's CRDs, ClusterRoles,
webhooks and resource names are shared. The release namespace is used in RBAC,
certificate DNS names, webhook references and CA injection annotations. All
namespaced resources explicitly use this namespace.

## Credentials and installation

Choose any namespace and use the same value for credentials and installation
(`my-game` below is only an example):

```bash
DUNE_NAMESPACE=my-game
kubectl create namespace "$DUNE_NAMESPACE"
python3 scripts/create-credentials.py --namespace "$DUNE_NAMESPACE"
helm upgrade --install dune . --namespace "$DUNE_NAMESPACE" --wait --timeout 15m \
  -f values.private.yaml
```

The helper also creates `dune-backup-credentials` with random S3 access keys and
the discovery label required by the database operator. Re-running it preserves
existing backup keys and repairs a missing label. Incomplete existing backup
credentials cause an error rather than automatic key rotation. Use
`--backup-secret-name <name>` if you change `backups.existingSecret`.

Create `values.private.yaml` locally (it is ignored by Git):

```yaml
images:
  registry: registry.example.com/dune-awakening-images
```

Replace the example registry with the path where you published the required images.
The helper prompts privately for an optional player login password and stores it in
`dune-credentials`, under `server-login-password`. Omit this key or leave it empty
for public player access. Player passwords are inserted at runtime, so they do not
appear in Helm values or the template ConfigMap. The upstream build still requires
them in the live BattleGroup, generated configuration, startup arguments and game
logs; restrict access to all of these.

The helper prompts privately for the Funcom self-hosting token, extracts its HostId,
and generates a world ID and independent passwords. It reuses an existing
`dune-credentials` Secret. Keep this Secret backed up with the database; do not
regenerate credentials or world identity for an existing installation.

You can instead provision a Secret yourself with these keys: `fls-token`,
`world-id`, `database-password`, `postgres-password`, `rmq-auth-secret`, `fls-apikey`.
Generate `fls-apikey` once as a random UUID and preserve it on upgrades. Optional
`server-login-password` sets the player password; newlines, quotes, apostrophes and
pipes are unsupported. Set
`credentials.existingSecret` if its name differs. `world-id` must be
`sh-<lowercase-HostId>-<six-lowercase-letters>`. The chart does not bundle the
cluster-specific SealedSecret from the original deployment. Manage it separately;
the helper's `--sealed-output` option writes both credential Secrets as a multi-document YAML file.

## Installing a release

Each published GitHub release runs the `Publish Helm chart` workflow, which
validates the chart and attaches `dune-awakening-<version>.tgz` to that release.
The release tag must match `Chart.yaml`'s version, with an optional `v` prefix.

After creating the namespace, credentials and `values.private.yaml` as described
above, download and install the chart archive. Choose an available release from
[GitHub releases](https://github.com/Corfus/dune-awakening-helm-chart/releases):

```bash
CHART_VERSION=0.4.0
CHART_TAG="v${CHART_VERSION}" # Use the release's exact tag, including any v prefix.
curl --fail --location \
  "https://github.com/Corfus/dune-awakening-helm-chart/releases/download/${CHART_TAG}/dune-awakening-${CHART_VERSION}.tgz" \
  --output "dune-awakening-${CHART_VERSION}.tgz"
helm upgrade --install dune "./dune-awakening-${CHART_VERSION}.tgz" \
  --namespace "$DUNE_NAMESPACE" --wait --timeout 15m -f values.private.yaml
```

## Image configuration

All image names are hardcoded in the chart. Registries include any project path,
without the image name or tag. Version values are Docker tags and should be quoted.

### Getting the images

This chart does not build or distribute the Funcom images. Obtain the official
Linux dedicated-server package from Steam (App `4754530`, depot `4754532`) and
prepare/publish the required images to a registry your Kubernetes nodes can
access. For example, SteamCMD can download the Linux server package into a local
directory:

```sh
steamcmd \
  +force_install_dir "$PWD/dune-server" \
  +login anonymous \
  +app_update 4754530 validate \
  +quit
```

The chart's current game image pin is `2205802-0-shipping` (depot manifest
`2891045198348848323`); its operator image pin is `v1.7.0`. Use the downloaded
package and the corresponding operator artifacts in your image build/publish
process, tagging the resulting images with the versions configured in the chart.
For example, a published game image might be
`registry.example.com/dune-awakening-images/seabass-server:2205802-0-shipping`;
set `images.registry` to `registry.example.com/dune-awakening-images`.
See [Image configuration](#image-configuration) below for the full list of
image names and tags the chart expects.

```yaml
images:
  registry: registry.example.com/dune-awakening-images
  operators:
    version: "v1.7.0"
  game:
    version: "2205802-0-shipping"
  postgres:
    version: "17.4-alpine-fc-13"
```

This renders images such as
`registry.example.com/dune-awakening-images/seabass-server:2205802-0-shipping`.
The same registry supplies all four `igw-k8s-*-operator` images, `igw-postgres`,
`seabass-server`, `seabass-server-bg-director`, `seabass-server-rabbitmq`,
`seabass-server-gateway` and `seabass-server-text-router`.

Auxiliary images have separate registry and version values under `images.yq`,
`images.python`, `images.pghero` and `images.filebrowser`. Their fixed names are
`mikefarah/yq`, `library/python`, `ankane/pghero` and `filebrowser/filebrowser`.
Unknown keys in `images` are rejected, including attempts to set image names.

`images.game.version` is required and must start with a positive numeric build
revision followed by a hyphen, such as `2205802-0-shipping`. The gateway revision
is extracted automatically (`2205802` in this example). Coordinate upstream changes
with CRDs, operator flags, webhook paths, the BattleGroup template and image pins;
changing a tag alone does not migrate schemas. Values determine the rendered
image references.

## Settings and lifecycle

[values.yaml](values.yaml) exposes node placement, storage class and sizes, world
title, stop flag, BattlEye, PvP mode, gameplay, per-map resources, credentials Secret
name and image settings. Defaults retain
20Gi RWO database storage, 5Gi RWX shared storage, and upstream map limits
(Survival 12Gi, Overmap 2Gi). Additional maps increase memory requirements.

### Daily database backups

Enable the operator's physical database backups in your values file:

```yaml
backups:
  enabled: true
  schedule: "0 3 * * *"
```

This schedules a backup every day at 03:00 UTC. Apply the values with your usual
`helm upgrade --install` command. Backups are disabled by default. The operator
manages scheduling through the database deployment; the chart does not create a
separate Kubernetes CronJob. Disabling `backups.enabled` removes the schedule and
turns off physical backup support, including WAL archiving.

The shipped `igw-postgres:17.4-alpine-fc-13` image uses Barman's S3 tools for
both base backups and WAL archives. The destination is
`s3://<bucket>/artifacts/<world-id>/database-backups/` (`world-id` comes from
your credentials Secret). When enabled, the chart runs a single SeaweedFS S3
service at `http://dune-backups.<namespace>.svc:8333`, pre-creates the bucket,
and mounts a dedicated `dune-backups` PVC at `/data`. Both object data and filer
metadata live on that PVC. There is no backup directory mounted in the database
pod itself.

Run the credential helper **before enabling backups** (it also supports existing
installations):

```sh
python3 scripts/create-credentials.py --namespace dune
```

It creates `dune-backup-credentials` with random `AWS_ACCESS_KEY_ID` and
`AWS_SECRET_ACCESS_KEY` values and the discovery label
`igw.funcom.com/backup-credentials: dune-backup-credentials`. Existing keys are
preserved. For GitOps, use `--sealed-output sealed-credentials.yaml` to encrypt
both Secrets into one file, including the backup discovery label. Do not commit
plaintext credentials.

If changing `backups.existingSecret`, pass the same name through the helper's
`--backup-secret-name` option. If managing credentials independently, provide
both nonempty keys and set the discovery label value to the Secret name.
SeaweedFS reads those same keys through explicit Secret references. The bootstrap
job also creates a labeled configuration Secret containing the internal endpoint,
region and bucket, which the database and restore utility pods import alongside
the credentials. The endpoint uses the storage Service's ClusterIP, discovered
through Kubernetes service environment variables, so the shipped Barman SDK uses
path-style requests instead of prepending the bucket to the DNS hostname. If the
Service is recreated with a different ClusterIP, run the Helm upgrade or Argo CD
sync again and restart the database pod to refresh its environment. Avoid defining
conflicting AWS/Barman variables in other Secrets selected by the database operator.

Optional storage settings (independent of the game database PVC):

```yaml
backups:
  enabled: true
  schedule: "0 3 * * *"
  existingSecret: dune-backup-credentials
  bucket: dune-backups
  storage:
    class: "" # Omit storageClassName to use the cluster default.
    size: 100Gi
```

The storage service uses `docker.io/chrislusf/seaweedfs:4.52`; registry and version
are configurable under `backups.image`. See the
[SeaweedFS release](https://github.com/seaweedfs/seaweedfs/releases/tag/4.52) and
[mini implementation](https://github.com/seaweedfs/seaweedfs/blob/4.52/weed/command/mini.go).
Only its S3 port is exposed through a ClusterIP Service. An always-created
NetworkPolicy restricts ingress to S3 from the release namespace, blocking the
storage engine's unauthenticated internal APIs. **A NetworkPolicy-enforcing CNI
is required**, even when `networkPolicy.enabled` is false. Other policies must
not grant access to the storage pod's internal ports. Traffic uses HTTP inside
the cluster; restrict cluster access and protect the PVC and credentials.

The PVC has Helm keep and Argo CD prune/delete protection, so disabling backups
or uninstalling the release retains its data. Deleting it manually can delete
all backups, depending on the storage class reclaim policy. Disabling backups
stops the S3 service too; re-enable it before accessing retained data. PVC size
changes require a storage class that supports expansion. Changing the bucket,
credentials, or storage class does not migrate existing data; plan those changes
separately. This is a single-instance destination, not an off-cluster copy.

Backup retention is enabled by default when backups are enabled. A Kubernetes
CronJob runs at **06:00 UTC daily**, keeping the latest **7 successful full
backups**, including manual backups. Kubernetes 1.27+ is required for its explicit
UTC time zone. Configure it independently of the full-backup schedule:

```yaml
backups:
  enabled: true
  retention:
    enabled: true
    keepLast: 7
    schedule: "0 6 * * *"
    dryRun: false
```

Cleanup uses the database image's `barman-cloud-backup-delete` with
`REDUNDANCY <keepLast>` and the same minimum redundancy. Barman removes obsolete
full backups and WAL no longer needed by retained backups; see
[Barman cloud deletion](https://docs.pgbarman.org/release/3.15.0/user_guide/barman_cloud.html#barman-cloud-backup-delete).
It does not apply generic object-age expiration, so the recovery chain for
retained backups is preserved. Seven backups is a count, not a seven-day
recovery window. If daily backups fail, the oldest retained backup and its WAL
may remain much longer. Monitor available space and backup failures.

Set `dryRun: true` to log the proposed deletions without removing objects, or set
`retention.enabled: false` to disable cleanup. To inspect or trigger cleanup:

```sh
kubectl -n dune get cronjob dune-backup-retention
kubectl -n dune create job --from=cronjob/dune-backup-retention \
  "backup-retention-$(date +%s)"
kubectl -n dune get jobs --sort-by=.metadata.creationTimestamp
kubectl -n dune logs job/<retention-job-name>
```

The job reads the current world ID from `credentials.existingSecret`, imports the
backup configuration and credentials, and only cleans that world's S3 prefix.
It lists backup and restore requests before cleanup and skips the run if one is
still active. An API error prevents deletion. The CronJob forbids overlapping
scheduled runs. Schedule cleanup outside backup/restore operations: the status
check is not a shared lock with the operator. Before a planned restore, suspend
the CronJob and wait for any running cleanup job to finish:

```sh
kubectl -n dune patch cronjob dune-backup-retention --type merge \
  -p '{"spec":{"suspend":true}}'
```

Resume afterward with the same patch using `false`. Avoid Helm/Argo CD changes
that recreate the CronJob during this maintenance window. Manually created
cleanup Jobs also need to finish; `concurrencyPolicy` only governs scheduled Jobs.

Retention deletes storage objects, not Kubernetes `DatabaseBackup` resources.
An old resource can still say `Succeeded` after its stored backup has expired;
verify the selected identifier is still present in the Barman catalog before
restoring. SeaweedFS reclaims deleted object space through background compaction,
so PVC filesystem usage may fall later than the object deletion. Retention is
not a hard disk quota and does not remove the backup PVC or credential Secrets.
Verify a successful restoration before relying on this feature.

Inspect backup requests and results in the release namespace:

```sh
kubectl -n dune get databasebackupschedules.igw.funcom.com
kubectl -n dune get databasebackups.igw.funcom.com
```

Check each backup's status, including `phase` and `identifier`. The bundled
`DatabaseRestore` API references that identifier to select a backup; test the
operator's restore procedure in an isolated environment before relying on it.
Keep `credentials.existingSecret` backed up securely alongside the database.
These are database backups; they do not back up arbitrary shared-volume files.

### Create a manual backup

Keep `backups.enabled: true` and wait for the database to be ready. This command
discovers the live BattleGroup name and aborts unless exactly one exists in the
namespace. Change `NS=dune` if needed:

```sh
(
NS=dune
BG=$(
  groups=$(kubectl -n "$NS" get battlegroups.igw.funcom.com -o jsonpath='{range .items[*]}{.metadata.name}{"\n"}{end}') || exit 1
  set -- $groups
  if [ "$#" -ne 1 ]; then
    echo "Expected exactly one BattleGroup in $NS; found $#. Aborting." >&2
    exit 1
  fi
  printf '%s' "$1"
) || exit 1

kubectl -n "$NS" create -f - <<YAML
apiVersion: igw.funcom.com/v1
kind: DatabaseBackup
metadata:
  generateName: manual-backup-
  labels:
    igw.funcom.com/battlegroup-id: "$BG"
spec:
  battleGroup: "$BG"
  originator: manual
YAML

kubectl -n "$NS" get databasebackups.igw.funcom.com --watch
)
```

The `igw.funcom.com/battlegroup-id` label is required by the operator's admission
webhook. Watch the newly created resource until its phase is `Succeeded`, then
press Ctrl+C to stop watching. `Failed` means that a backup was requested but did
not complete. Inspect its status and runner pod:

```sh
NS=dune
BACKUP=manual-backup-replace-with-created-name
kubectl -n "$NS" describe databasebackup "$BACKUP"
POD=$(kubectl -n "$NS" get databasebackup "$BACKUP" \
  -o jsonpath='{.status.runner.podName}')
kubectl -n "$NS" logs "$POD" --all-containers --since=15m --tail=200
kubectl -n "$NS" logs -l control-plane=database-controller-manager \
  --all-containers --since=15m --tail=200 --prefix
```

### Restore an earlier game state

A restore **replaces the current database** and requires downtime. Stop player
activity and other database writers, and take a successful manual backup of the
current state first. Keep the original world identity and credentials, the S3
service and `backups.enabled: true`. Test this procedure in an isolated environment
before using it on a live world; end-to-end restoration has not been validated by
this chart's render tests.

Set your namespace, then list successful backups and their stored identifiers.
The restore command below independently discovers the live BattleGroup:

```sh
NS=dune
kubectl -n "$NS" get databasebackups.igw.funcom.com \
  --sort-by=.metadata.creationTimestamp \
  -o custom-columns='NAME:.metadata.name,WORLD:.spec.battleGroup,PHASE:.status.phase,FINISHED:.status.finishTime,IDENTIFIER:.status.identifier'

BACKUP=replace-with-successful-backup-resource-name
BACKUP_ID=$(kubectl -n "$NS" get databasebackup "$BACKUP" \
  -o jsonpath='{.status.identifier}')
```

Select a `Succeeded` backup belonging to your live BattleGroup and verify that `BACKUP_ID` is
nonempty. `spec.backup` uses this **stored identifier**, rather than assuming that
the Kubernetes resource name is the storage identifier.

Retention may already have removed an older backup even though its Kubernetes
resource still says `Succeeded`. List the live storage catalog from a running
database pod and verify the selected identifier/name is still available:

```sh
POD=replace-with-running-database-pod-name
kubectl -n "$NS" exec "$POD" -- sh -ec '
  barman-cloud-backup-list --cloud-provider aws-s3 \
    --endpoint-url "$AWS_ENDPOINT_URL" \
    "s3://$BARMAN_CLOUD_BUCKET_NAME/artifacts/$BATTLEGROUP" database-backups
'
```

Choose a UTC recovery time **after the selected base backup completed**, but
before the changes you want to undo. Recovery needs the corresponding archived
WAL as well as the base backup. Replace the example timestamp below with that
time. Omitting `targetTime` lets the shipped restore script replay available WAL
to its end, so selecting an old base backup alone does not necessarily roll the
world back to its old state.

```sh
(
NS=dune
BG=$(
  groups=$(kubectl -n "$NS" get battlegroups.igw.funcom.com -o jsonpath='{range .items[*]}{.metadata.name}{"\n"}{end}') || exit 1
  set -- $groups
  if [ "$#" -ne 1 ]; then
    echo "Expected exactly one BattleGroup in $NS; found $#. Aborting." >&2
    exit 1
  fi
  printf '%s' "$1"
) || exit 1
TARGET_TIME='2026-11-05T17:30:00Z' # Replace with your intended recovery time.
: "${BACKUP_ID:?Select a successful backup with a nonempty stored identifier}"

kubectl -n "$NS" create -f - <<YAML
apiVersion: igw.funcom.com/v1
kind: DatabaseRestore
metadata:
  generateName: manual-restore-
  labels:
    igw.funcom.com/battlegroup-id: "$BG"
spec:
  battleGroup: "$BG"
  backup: "$BACKUP_ID"
  targetTime: "$TARGET_TIME"
  originator: manual
YAML

kubectl -n "$NS" get databaserestores.igw.funcom.com --watch
)
```

Wait for the new restore's phase to become `Succeeded` before reopening player
access, then verify the intended world state. For a failed restore, inspect
`kubectl -n "$NS" describe databaserestore <restore-name>` and the database
operator's logs. Do not repeatedly submit restore requests while one is active.

### World settings

Set anti-cheat and combat rules in your values file:

```yaml
world:
  battlEyeEnabled: false
  pvpMode: NoPVP
```

`world.battlEyeEnabled` accepts `true` or `false`; the default `null` leaves the
game image's BattlEye setting unchanged. It renders `BattlEye.Enabled` in
`UserEngine.ini`. Explicit BattlEye launch arguments take precedence over this setting.
`world.pvpMode` renders `PVPMode` in `UserServerCustomSettings.ini`: `NoPVP` selects
PvE, `Limited` (default) retains normal PvP zones, and `FullPVP` selects PvP everywhere.
Upgrade the release to apply these values, then restart the full battlegroup through
Funcom lifecycle controls to load the settings. Rendering checks do not verify
anti-cheat enforcement or combat rules in a running game.

### Gameplay customization

All settings below live under `world.gameplay`. Numeric multipliers default to `1`.
Zero disables the corresponding effect only where the allowed range includes zero.
These keys and ranges come from the shipped `UserServerCustomSettings.ini` in
Funcom’s [self-hosted server package](https://duneawakening.com/self-hosted-servers/).
The chart exposes the existing settings without changing their defaults; gameplay behavior still requires
verification in a running server.

| Value | Allowed values | Purpose / default |
|---|---|---|
| `waterExtractionRate` | 0.1–10 | Water extraction time; higher takes longer |
| `fuelBurnTimeMultiplier` | 0–10 | Fuel burn multiplier; zero removes fuel burn |
| `playerDamageToPlayer` | 0.1–10 | Player damage to players |
| `playerDamageToNPC` | 0.1–10 | Player damage to NPCs |
| `playerDamageToVehicle` | 0.1–10 | Player damage to vehicles |
| `npcHealth` | 0.1–10 | NPC health |
| `npcDamageToPlayer` | 0.1–10 | NPC damage to players |
| `npcDamageToNPC` | 0.1–10 | NPC damage to NPCs |
| `npcRespawnMultiplier` | 0.1–10 | NPC respawn speed; higher respawns sooner |
| `pvpDamageStructures` | 0–10 | Player damage to unshielded bases; zero disables it |
| `playerStaminaDrain` | 0.1–10 | Stamina drain; higher drains faster |
| `intelPointsGainMultiplier` | 0–10 | Intel Point gain; zero disables it |
| `playerShieldDamageAbsorptionMultiplier` | 0.1–10 | Player shield absorption; higher lasts longer |
| `npcShieldDamageAbsorptionMultiplier` | 0.1–10 | NPC shield absorption; higher lasts longer |
| `landsraadContributionMultiplier` | 0–10 | Landsraad contribution gain |
| `landsraadSpecializationXpMultiplier` | 0–10 | Landsraad specialization XP gain |
| `landsraadFactionStandingMultiplier` | 0–10 | Landsraad faction standing changes |
| `buildingRestrictionsEnabled` | boolean | Enforce no-build zones; default `true` |
| `gatheringMultiplier` | 0.1–10 | Hand and vehicle mining yield |
| `xpMultiplier` | 0–10 | Global XP gain |
| `combatXpMultiplier` | 0–10 | Combat XP gain |
| `gatheringXpMultiplier` | 0–10 | Gathering XP gain |
| `missionXpMultiplier` | 0–10 | Mission XP gain |
| `craftingTimeMultiplier` | 0–5 | Crafting/refining time; zero is instant |
| `craftingCostMultiplier` | 0–10 | Crafting costs; zero removes costs |
| `buildingCostMultiplier` | 0–10 | Building costs; zero removes costs |
| `inventoryVolumeMultiplier` | 0.1–10 | Carrying capacity |
| `lootRespawnSpeed` | 0.1–10 | Higher values mean slower loot respawn |
| `resourceRespawnSpeed` | 0.1–10 | Higher values mean faster resource respawn |
| `equipmentDropOnDeath` | `All`, `Backpack`, `Default`, `None` | Equipment loss; default `Default` |
| `sandwormDeathPenalty` | `All`, `Backpack`, `Default`, `None` | Sandworm death consequences; default `All` |
| `playerDeathLootRule` | `DependsOnSecurityZone`, `NeverAllowOtherPlayers`, `AlwaysAllowOtherPlayers` | Who can loot dead players; default `DependsOnSecurityZone` |
| `itemDurabilityDrainMultiplier` | 0–10 | Item durability drain |
| `maxDurabilityLossEnabled` | boolean | Permanent maximum durability loss; default `true` |
| `vehicleDurabilityDamageMultiplier` | 0–10 | Vehicle durability damage |
| `sandwormsEnabled` | boolean | Worm spawning and danger zones; default `true` |
| `sandstormsEnabled` | boolean | Ordinary sandstorms and storm treasure; default `true` |
| `coriolisStormsEnabled` | boolean | Coriolis storm auto-spawning; default `true` |
| `buildingPieceLimitMultiplier` | 0.1–10 | Building piece limits |
| `maxBases` | integer 0–10, or `null` | Base count; default `null` preserves the image default |
| `infiniteBuildingStability` | boolean | Infinite building stability; default `false` |
| `dynamicBuildingDamageEnabled` | boolean | Environmental building damage; default `true` |
| `thirstMultiplier` | 0–10 | Thirst rate |
| `heatBuildupMultiplier` | 0–10 | Heat buildup rate |

For example:

```yaml
world:
  pvpMode: NoPVP
  gameplay:
    gatheringMultiplier: 2
    xpMultiplier: 2
    craftingTimeMultiplier: 0.5
    equipmentDropOnDeath: "None"
    sandwormDeathPenalty: Backpack
    maxBases: 5
    coriolisStormsEnabled: false
```

Gathering and sandworm/sandstorm settings are synchronized across the custom,
engine and game INI files. Coriolis storms have their own independent switch.
The remaining defaults are retained, including landclaim expansion limits and
other advanced building constraints; changing `maxBases` only changes base count.
Avoid conflicting manual overrides of the same keys. Apply a Helm upgrade and
restart the battlegroup after changing gameplay settings.

### Taxes

`world.taxation` configures `[/Script/DuneSandbox.TaxationSettings]` in the global
`UserGame.ini`. Defaults match the bundled game image: taxes are disabled.

| Value | Purpose / default |
|---|---|
| `enabled` | Master switch; `false` |
| `cycleLengthSeconds` | Positive integer billing interval in seconds; `1209600` (14 days) |
| `paymentItemPerHour` | Nonnegative base payment-item rate per hour; `11.905` |
| `spicePerHour` | Nonnegative base spice rate per hour; `11.90475` |
| `costMultiplierPerLandclaim` | Ordered nonnegative scaling table; `[0, 0.5, 1, 1.5, 2, 2.5]` |
| `costMultiplierPerVerticalExtension` | Ordered nonnegative scaling table; `[0, 0.5, 1, 1.5, 2, 2.5]` |

Each multiplier list replaces the inherited INI array, preserving order and duplicate
entries. Tables start at index zero and scale costs by the corresponding count.
Keep enough entries for the counts permitted by your building settings; behavior
beyond the table is unverified. Both hourly rate keys exist in the shipped image;
the game determines which applies. These are image configuration keys, not
live-tested guarantees of billing behavior.

For example, to enable taxes with a seven-day cycle while retaining default rates:

```yaml
world:
  taxation:
    enabled: true
    cycleLengthSeconds: 604800
```

Apply a Helm upgrade and restart the battlegroup after changing these settings.

### Per-map CPU and memory

`world.mapResources` accepts existing map names with `requests` and `limits`, each
containing optional `cpu` and `memory` quantities. For example:

```yaml
world:
  mapResources:
    Survival_1:
      requests: {cpu: "1", memory: 8Gi}
      limits: {cpu: "4", memory: 16Gi}
    DeepDesert_1:
      requests: {cpu: 500m, memory: 10Gi}
```

Partial overrides preserve that map's original memory limit: Survival has 12Gi,
Deep Desert 15Gi, and other maps have 2Gi, 3Gi or 6Gi. By default, CPU limits and
resource requests are omitted. Overrides affect existing maps and do not enable
maps, increase replicas or change database/operator resources. All 38 bundled
maps are supported; unknown names and resource keys are rejected.

Quote CPU quantities (`"1"`, `"0.5"`, `"500m"`); CPU precision is limited to
millicores. Memory quantities are strings such as `8Gi`, `500M` or `"1073741824"`.
Keep requests within limits and node capacity; Kubernetes validates scheduling
constraints when the operator creates workloads. An empty override retains the
map's default resources.

Advanced map settings, replicas, region and director settings live in
`files/battlegroup.yaml`. Global INI templates live in `files/UserEngine.ini`,
`files/UserServerCustomSettings.ini`, and the embedded `UserGame.ini` in
`files/battlegroup.yaml`. The Helm-rendered template is
stored in a ConfigMap; never apply the unresolved file directly. Keep region
arguments and utility environment variables consistent.

The post-install/post-upgrade Job renders credentials at runtime, applies the two
environment Secrets and the BattleGroup using server-side apply, and retries
transient admission/API startup failures. It runs without privileges or a Docker
daemon. The Job succeeds when configuration is accepted, before all maps are
necessarily ready. Inspect progress with:

```bash
kubectl -n dune get battlegroups,pods,pvc,svc
kubectl -n dune logs deployment/battlegroupoperator-controller-manager
```

To discover the live BattleGroup name and restart it without changing Helm
values, run:

```bash
(
NS=dune
BG=$(
  groups=$(kubectl -n "$NS" get battlegroups.igw.funcom.com -o jsonpath='{range .items[*]}{.metadata.name}{"\n"}{end}') || exit 1
  set -- $groups
  if [ "$#" -ne 1 ]; then
    echo "Expected exactly one BattleGroup in $NS; found $#. Aborting." >&2
    exit 1
  fi
  printf '%s' "$1"
) || exit 1
kubectl -n "$NS" create -f - <<EOF
apiVersion: igw.funcom.com/v1
kind: ServerRestart
metadata:
  generateName: manual-restart-
spec:
  mode: BattleGroup
  battleGroup: "$BG"
  reason: Manual restart
EOF
)
```

The bootstrap sets the live BattleGroup name from the `world-id` credential.
This command discovers it and aborts if the namespace has zero or multiple
BattleGroups.

Replace `dune` with your namespace if needed. Each invocation creates a new
restart request and disconnects players. The operator must be running and
`world.stop` must be `false`. Watch the restart progress until the phase is
`Succeeded` or `Failed`:

```bash
kubectl -n dune get serverrestarts -w
```

Press Ctrl+C to stop watching; the restart continues independently.

Set `world.stop: true` and upgrade to stop the world through Funcom's operator;
set it to false and upgrade to restart. After changing player login passwords,
restart running maps through Funcom lifecycle controls to pick up launch arguments.
For token rotation, replace only `fls-token` in the existing Secret, then upgrade.

## Security boundaries

The unauthenticated upstream file browser is suspended by default. Keep it suspended;
the operator starts it with `--noauth` and host networking. Use a dedicated namespace
and firewall node access to the required game ports. Optional network policies
provide additional protection for workloads on the pod network, as described below.

Operator writes and pod execution are limited to the release namespace. However,
Funcom v1.7.0 operators have cluster-wide caches and no namespace-scoping flag, so
cluster-wide read access (including Secrets and custom resources) remains necessary.
Use a dedicated cluster if unrelated credentials must be isolated. Fully removing
these reads requires upstream operator support; namespace-only read permissions
would prevent the current operators from starting correctly.

Database and superuser passwords and the Funcom token are substituted into the live
BattleGroup and propagated to child custom resources. The bundled database CRDs
accept literal password strings, not Secret references. Treat access to these
resources, pod specifications, logs and backups as credential access, even for
read-only users. Secret encryption at rest alone does not protect credentials in
custom resources; configure encryption for those resources too. Eliminating these
copies requires an upstream schema/operator change.

Chart packaging excludes local private values, common Secret filenames, private
keys and editor state via `.helmignore`. Use these filenames for local credentials
and inspect archives before publishing. Arbitrarily named sensitive files must
stay outside the chart directory.

## Network policies

Policies are opt-in. The following configuration uses only standard
Kubernetes NetworkPolicies and requires no node or API server addresses.

```yaml
networkPolicy:
  enabled: true
```

On a single node with a local control plane, this configuration relies on
[Kubernetes allowing traffic from a pod's own node](https://kubernetes.io/docs/concepts/services-networking/network-policies/).
Verify that the CNI treats the API server and host-networked game servers as
local node clients. Other processes on that host can also reach the pods.

For a remote control plane or workloads on multiple nodes, arrange access
from the API server to operator webhooks on TCP 9443 and from host-networked
game servers to PostgreSQL on TCP 15432 and admin RabbitMQ on TCP 5672.
Missing access can block admission or world startup. Remove obsolete
`nodeCIDRs` and `apiServerCIDRs` values before upgrading.

**Optional Calico host rules.** Set `networkPolicy.calico.enabled: true`
only if you need additional access from other nodes. This option requires the
`projectcalico.org/v3` NetworkPolicy API and
[automatic Calico HostEndpoints](https://docs.tigera.io/calico/latest/network-policy/hosts/kubernetes-nodes).
Installing Calico alone does not guarantee either prerequisite. Check both
before enabling the policies.

```bash
kubectl api-resources --api-group=projectcalico.org
kubectl get hostendpoints.projectcalico.org -L projectcalico.org/created-by,kubernetes.io/hostname,node-role.kubernetes.io/control-plane,node-role.kubernetes.io/master
```

Verify that the API lists `networkpolicies` and that the host endpoints carry
`projectcalico.org/created-by=calico-kube-controllers` and
`kubernetes.io/hostname`. Webhook calls must originate from endpoints with
the `node-role.kubernetes.io/control-plane` or `node-role.kubernetes.io/master`
label. Calico tracks the node addresses. These rules trust processes on the
selected hosts, including host-networked workloads. They cannot distinguish
individual processes.

The chart leaves cluster-wide host endpoints unchanged. If discovery lists
only `crd.projectcalico.org/v1`, keep `networkPolicy.calico.enabled` disabled.

To enable optional RabbitMQ metrics access, use the following values.

```yaml
networkPolicy:
  enabled: true
  monitoring:
    enabled: true
    namespaceSelector:
      matchLabels:
        kubernetes.io/metadata.name: monitoring
    podSelector:
      matchLabels:
        app.kubernetes.io/name: prometheus
    ports:
      - protocol: TCP
        port: 15692
```

The chart applies default-deny ingress to the release namespace and adds
the following allowances.

- Optional Calico rules allow matching nodes to reach PostgreSQL on TCP 15432
  and admin RabbitMQ on TCP 5672. Matching control-plane hosts can also reach
  the four operator webhooks on TCP 9443.
- Game servers, the text router, gateway and director in the release namespace
  can reach PostgreSQL and RabbitMQ AMQP. The database controller, database pods
  and database utilities including PgHero and the database monitor can also
  reach PostgreSQL. RabbitMQ pods can reach the
  text router for HTTP authentication on operator-assigned ports. That rule
  restricts the source and destination pods but allows all ports between them.
- When backups are enabled, a separate policy permits same-namespace S3 clients
  on TCP 8333.
- Player traffic to `role: igw-server` on UDP 7777–7810, configurable under
  `networkPolicy.game.port` and `endPort`.
- Player traffic to `role: igw-message-queue, messagequeue: game` on the container's
  named TCP `amqp` port (5672), behind NodePort 31982. Admin RabbitMQ and management
  ports receive no public allowance.
- Optional monitoring of RabbitMQ pods only, from pods matching both configured
  selectors on the configured ports. The default metrics port is TCP 15692.

Player ports accept all sources by default. To restrict them, supply a nonempty
`networkPolicy.playerCIDRs` list. Include the observed source addresses of game
servers and the gateway that need game AMQP. The gateway uses NodePort 31982.
Source NAT can make external players appear to come from the same node as an
internal client. Enforce player restrictions at the firewall before NAT in
that case. Adding a node to `playerCIDRs` grants it both game AMQP and game UDP.

Before rollout, compare `kubectl get pods -n <namespace> --show-labels` with
the rendered selectors. In particular, verify the operator-created roles
`igw-database`, `igw-database-utility`, `igw-database-monitor`,
`igw-database-pghero`, `igw-server-gateway` and
`igw-battlegroup-director`. Missing or different labels can block internal
connections. On upgrade, ensure the old `dune-allow-namespace` and
`dune-allow-nodes` policies are pruned. Keep the namespace dedicated to trusted
workloads because anyone able to create pods can supply matching labels.

The chart does not restrict outbound traffic, preserving DNS, Kubernetes API,
storage and Funcom connections. It does not override existing egress restrictions.
Other namespaces can still reach the explicitly allowed public ports, but receive
no general internal-service access unless their traffic appears as a trusted node.
The policies affect unrelated pods too if you put them in the release namespace.

Kubernetes 1.25+ and a network plugin that enforces NetworkPolicy and `endPort`
ranges are required when enabling policies. The upstream v1.7.0 game servers and
file browser use `hostNetwork: true`; enforcement for these pods depends on the
network plugin and may be bypassed. Node-originated traffic is also not fully
restricted by ordinary NetworkPolicies. The file browser remains suspended and has
no chart policy allowing ingress, but this cannot guarantee host-network isolation.
Keep the node firewall in place. Kubernetes allow rules are additive. Calico
policies also depend on tier and rule ordering. See the [Kubernetes NetworkPolicy documentation](https://kubernetes.io/docs/concepts/services-networking/network-policies/).

Before relying on these policies, verify player connectivity, map startup, RabbitMQ,
webhook admission and monitoring in a test cluster. Confirm that a pod in another
namespace cannot reach database or RabbitMQ management ports. Helm validation
checks policy rendering and intended permissions; it does not test CNI enforcement.

Helm installs CRDs from `crds/` but does not upgrade or delete them. Review and apply
CRD changes explicitly before upgrading operators. The hook-created BattleGroup
and environment Secrets are outside Helm ownership; uninstall does not remove them
or their data. Stop the world explicitly before uninstalling operators.

## Argo CD and migration

Argo CD can render the chart directly from this GitHub repository, pinned to a
release tag; no Helm repository or downloaded chart archive is required. Replace
the example tag, image registry and storage class below with your own settings.
Use an existing release tag, including its exact `v` prefix
if present.

Before syncing, meet the [prerequisites](#prerequisites), create your destination
namespace and provision `dune-credentials` there as described in
[Credentials and installation](#credentials-and-installation). Keep credentials
managed separately from the Application; do not put secrets in its Helm values.

Save this as `application.yaml`:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: dune
  namespace: argocd
spec:
  project: default
  source:
    repoURL: https://github.com/Corfus/dune-awakening-helm-chart.git
    targetRevision: v0.4.0
    path: .
    helm:
      releaseName: dune
      valuesObject:
        images:
          registry: registry.example.com/dune-awakening-images
        storage:
          class: your-storage-class
        credentials:
          existingSecret: dune-credentials
  destination:
    server: https://kubernetes.default.svc
    namespace: my-game
  syncPolicy:
    syncOptions:
      - CreateNamespace=true
```

Apply the Application and perform a full sync:

```bash
kubectl apply -f application.yaml
argocd app sync dune
```

Argo CD passes the destination namespace to Helm as `.Release.Namespace`. A full
sync runs the Sync hook; selective syncs skip hooks. Existing Argo CD sync waves
and CRD server-side-apply/prune protections are retained. To upgrade, update
`targetRevision` to the next release tag, review any required values or CRD
changes, apply the Application and perform another full sync.

For an existing Kustomize installation, back up the credentials Secret and database,
keep the namespace and world ID unchanged, and switch the existing Argo CD
Application's source to this chart repository. Preserve its name so resource
tracking continues; use the same release name. Keep the existing SealedSecret
managed separately and prevent it being pruned during the source switch. Do not run
two Applications managing the same operators. When switching to Helm CLI instead,
existing resources require an explicit ownership handover; a direct install will
reject resources without Helm ownership metadata.

