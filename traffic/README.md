# Public Traffic video analytics

Public Traffic is an authenticated video-processing package, isolated from the existing Energy, Industrial and Civic inference/federated-learning pipelines. It accepts MP4 uploads, browser webcam frames, and explicitly allowlisted RTSP/RTSPS sources. It uses a local Ultralytics YOLO detection checkpoint and one ByteTrack tracker per processing session. If the model or inference dependencies are unavailable, upload and source configuration still work, while analysis fails explicitly; the service does not emit substitute predictions.

## Runtime setup

Install `requirements-traffic.txt` into the Python environment used by `platform/app.py`. The runtime is pinned to Ultralytics 8.4.271, distributed under AGPL-3.0; review licensing before deployment. The application does not download model weights. Configure `URJASETU_TRAFFIC_MODEL_PATH` to a local compatible detection checkpoint. The default is `%LOCALAPPDATA%\UrjaSetu\models\yolo11n.pt` on Windows and `~/.cache/urjasetu/models/yolo11n.pt` elsewhere. Checkpoint class IDs are validated against the supported COCO vehicle mapping (car, motorcycle, bus, truck) before inference. Other classes, including auto-rickshaws, are not reported.

## Sources and access

- Uploads are MP4 only. OpenCV checks container metadata, decodes frames, and enforces configurable byte and duration limits.
- Browser webcam capture requires an authenticated Civic-authorized session, operator camera permission, and HTTPS or localhost. Frames are sent over an authenticated WebSocket; they are not saved as source video.
- RTSP/RTSPS source hostnames must be listed exactly in `URJASETU_TRAFFIC_RTSP_ALLOWED_HOSTS` (comma-separated). The host must also be authorized by the operator and reachable under host/firewall policy. RTSP URLs are encrypted in SQLite using `URJASETU_TRAFFIC_CREDENTIAL_KEY`; keep that Fernet key outside the repository and stable across restarts.
- Session metadata, metrics, recommendations, and processing events are stored in a dedicated SQLite database under the Traffic storage directory. API access is authenticated and session-scoped; uploaded video is not exposed as a public static file.

## Storage and metrics

By default, uploads are kept under the operating system temp directory in `urjasetu-public-traffic`. Configure storage and retention with:

- `URJASETU_TRAFFIC_STORAGE_DIR`
- `URJASETU_TRAFFIC_MAX_UPLOAD_BYTES`
- `URJASETU_TRAFFIC_MAX_DURATION_SECONDS`
- `URJASETU_TRAFFIC_VIDEO_RETENTION_HOURS`
- `URJASETU_TRAFFIC_METADATA_RETENTION_DAYS`
- `URJASETU_TRAFFIC_CLEANUP_INTERVAL_SECONDS`
- `URJASETU_TRAFFIC_WEBCAM_IDLE_TIMEOUT_SECONDS`

Expired videos are cleaned at startup, on relevant API requests, and periodically while the application runs. Metric, recommendation, and event history is pruned to the metadata-retention window. On POSIX, the storage directory is restricted to the current user; on Windows, it inherits the configured directory's ACL, which should be secured for deployment.

Vehicle counts, tracking, flow and lane occupancy are derived only from actual model output and operator-supplied video. Configure lane polygons, counting lines, congestion thresholds, and meters-per-pixel using measured camera geometry. Directional flow is unavailable until a counting line is configured, then rates are normalized over the observed interval (up to a 60-second window). Queue length is unavailable without lanes; physical speed is omitted without a scale. Default congestion thresholds are heuristics, not local traffic standards. Recommendations are advisory only and do not actuate traffic signals. Forecasting is explicitly unavailable; face/license-plate blurring is not implemented. No municipal CCTV or real Amravati source is provided by this repository.

## Public test footage

An 8-second MP4 demo clip was prepared locally from [Ayalon Freeway Azrieli Towers View P1150161](https://commons.wikimedia.org/wiki/File:Ayalon_Freeway_Azriely_Towers_View_P1150161.ogv), filmed by Deror_avi and licensed CC BY-SA 3.0. The original and converted clips are kept outside the repository under `%LOCALAPPDATA%\UrjaSetu\samples`; the footage is from Tel Aviv, not Amravati. Preserve the attribution and license when reusing it.
