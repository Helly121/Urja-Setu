import React, { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  Camera,
  CheckCircle2,
  CircleStop,
  Clock3,
  Gauge,
  Play,
  RefreshCw,
  Save,
  Upload,
  Video,
} from 'lucide-react';
import type { AuthSession } from '../../types/platform';
import type {
  TrafficCameraConfiguration,
  TrafficForecastResponse,
  TrafficMetrics,
  TrafficModelStatus,
  TrafficPoint,
  TrafficRecommendation,
  TrafficVideoSession,
} from '../../types/publicTraffic';
import {
  acknowledgeTrafficRecommendation,
  buildTrafficWebSocketUrl,
  createTrafficSource,
  decideTrafficRecommendation,
  fetchTrafficForecast,
  fetchTrafficMetrics,
  fetchTrafficModelStatus,
  fetchTrafficRecommendations,
  fetchTrafficSession,
  fetchTrafficVideo,
  listTrafficSessions,
  retryTrafficProcessing,
  startTrafficProcessing,
  stopTrafficProcessing,
  updateTrafficCameraConfiguration,
  uploadTrafficVideo,
} from '../../services/publicTrafficApi';

interface PublicTrafficDashboardProps {
  session: AuthSession;
}

function formatBytes(value: number): string {
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  return `${(value / (1024 * 1024)).toFixed(1)} MB`;
}

function formatDuration(seconds: number): string {
  const minutes = Math.floor(seconds / 60);
  const remainingSeconds = seconds - minutes * 60;
  return minutes > 0
    ? `${minutes}m ${remainingSeconds.toFixed(1)}s`
    : `${remainingSeconds.toFixed(1)}s`;
}

const fieldClass =
  'w-full rounded-lg border border-[#26384D] bg-[#050D18] px-3 py-2 text-xs text-slate-100 outline-none focus:border-cyan-400';
const buttonClass =
  'inline-flex items-center justify-center gap-2 rounded-lg bg-cyan-400 px-3 py-2 text-xs font-semibold text-slate-950 transition hover:bg-cyan-300 disabled:cursor-not-allowed disabled:opacity-40';
const panelClass = 'rounded-xl border border-[#1B2C42] bg-[#081322] p-5';

export const PublicTrafficDashboard: React.FC<PublicTrafficDashboardProps> = ({ session }) => {
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [trafficSessions, setTrafficSessions] = useState<TrafficVideoSession[]>([]);
  const [trafficSession, setTrafficSession] = useState<TrafficVideoSession | null>(null);
  const [modelStatus, setModelStatus] = useState<TrafficModelStatus | null>(null);
  const [metrics, setMetrics] = useState<TrafficMetrics[]>([]);
  const [recommendations, setRecommendations] = useState<TrafficRecommendation[]>([]);
  const [uploading, setUploading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [annotatedUrl, setAnnotatedUrl] = useState<string | null>(null);
  const [rtspUrl, setRtspUrl] = useState('');
  const [rtspName, setRtspName] = useState('');
  const [cameraName, setCameraName] = useState('');
  const [metersPerPixel, setMetersPerPixel] = useState('');
  const [lowThreshold, setLowThreshold] = useState('5');
  const [moderateThreshold, setModerateThreshold] = useState('12');
  const [highThreshold, setHighThreshold] = useState('24');
  const [geometryJson, setGeometryJson] = useState('{\n  "lanes": [],\n  "counting_lines": []\n}');
  const [configSavedMessage, setConfigSavedMessage] = useState<string | null>(null);
  const [forecast, setForecast] = useState<TrafficForecastResponse | null>(null);
  const [drawMode, setDrawMode] = useState<'off' | 'lane' | 'line' | 'calibrate'>('off');
  const [draftPoints, setDraftPoints] = useState<TrafficPoint[]>([]);
  const [lineDirection, setLineDirection] = useState<'inbound' | 'outbound'>('inbound');
  const [knownDistanceMeters, setKnownDistanceMeters] = useState('');
  const [cameraCapturing, setCameraCapturing] = useState(false);
  const videoRef = useRef<HTMLVideoElement>(null);
  const webcamSocketRef = useRef<WebSocket | null>(null);
  const webcamStreamRef = useRef<MediaStream | null>(null);
  const webcamTimerRef = useRef<number | null>(null);
  const latestAnnotatedUrlRef = useRef<string | null>(null);

  const refreshSessions = async (selectedId?: string) => {
    const items = await listTrafficSessions(session);
    setTrafficSessions(items);
    const wantedId = selectedId ?? trafficSession?.session_id;
    if (wantedId) {
      const current = items.find((item) => item.session_id === wantedId);
      if (current) setTrafficSession(current);
    }
    return items;
  };

  useEffect(() => {
    if (session.isReplayMode) return;
    let cancelled = false;
    Promise.all([listTrafficSessions(session), fetchTrafficModelStatus(session)])
      .then(([items, model]) => {
        if (cancelled) return;
        setTrafficSessions(items);
        setModelStatus(model);
      })
      .catch((reason: unknown) => {
        if (!cancelled) setError(reason instanceof Error ? reason.message : 'Traffic service is unavailable.');
      });
    return () => {
      cancelled = true;
    };
  }, [session]);

  useEffect(() => {
    if (!trafficSession) {
      setMetrics([]);
      setRecommendations([]);
      setForecast(null);
      return;
    }
    let cancelled = false;
    const sessionId = trafficSession.session_id;
    const refresh = async () => {
      try {
        const [updated, history, alerts, nextForecast] = await Promise.all([
          fetchTrafficSession(sessionId, session),
          fetchTrafficMetrics(sessionId, session),
          fetchTrafficRecommendations(sessionId, session),
          fetchTrafficForecast(sessionId, session),
        ]);
        if (cancelled) return;
        setTrafficSession(updated);
        setMetrics(history);
        setRecommendations(alerts);
        setForecast(nextForecast);
      } catch (reason) {
        if (!cancelled) setError(reason instanceof Error ? reason.message : 'Could not refresh this session.');
      }
    };
    void refresh();
    const timer = window.setInterval(() => void refresh(), 2500);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [trafficSession?.session_id, session]);

  useEffect(() => {
    if (!trafficSession) return;
    const configuration = trafficSession.camera_configuration;
    setCameraName(configuration?.name ?? trafficSession.original_filename);
    setMetersPerPixel(
      configuration?.meters_per_pixel == null ? '' : String(configuration.meters_per_pixel),
    );
    setLowThreshold(String(configuration?.low_max_vehicles ?? 5));
    setModerateThreshold(String(configuration?.moderate_max_vehicles ?? 12));
    setHighThreshold(String(configuration?.high_max_vehicles ?? 24));
    setGeometryJson(
      JSON.stringify(
        {
          lanes: configuration?.lanes ?? [],
          counting_lines: configuration?.counting_lines ?? [],
        },
        null,
        2,
      ),
    );
  }, [trafficSession?.session_id]);

  useEffect(() => {
    if (
      session.isReplayMode ||
      !trafficSession ||
      !['queued', 'processing', 'completed', 'stopped'].includes(trafficSession.processing_status)
    ) {
      return;
    }
    let cancelled = false;
    fetchTrafficModelStatus(session)
      .then((status) => {
        if (!cancelled) setModelStatus(status);
      })
      .catch((reason: unknown) => {
        if (!cancelled) {
          setError(reason instanceof Error ? reason.message : 'Could not refresh the Traffic model status.');
        }
      });
    return () => {
      cancelled = true;
    };
  }, [trafficSession?.processing_status, session]);

  useEffect(() => {
    if (
      !trafficSession ||
      !['queued', 'processing', 'stopping', 'completed'].includes(trafficSession.processing_status)
    ) {
      return;
    }
    const socket = new WebSocket(
      buildTrafficWebSocketUrl(
        `/sessions/${encodeURIComponent(trafficSession.session_id)}/metrics`,
        session,
      ),
    );
    socket.onmessage = (event) => {
      try {
        const envelope = JSON.parse(String(event.data)) as {
          type?: string;
          data?: TrafficMetrics | TrafficRecommendation | { status?: string };
        };
        if (envelope.type === 'traffic_metrics' && envelope.data && 'visible_tracks' in envelope.data) {
          const incoming = envelope.data;
          setMetrics((previous) => {
            const next = [...previous.filter((item) => item.timestamp !== incoming.timestamp), incoming];
            return next.slice(-100);
          });
        } else if (
          envelope.type === 'traffic_recommendation' &&
          envelope.data &&
          'recommendation_id' in envelope.data
        ) {
          const incoming = envelope.data;
          setRecommendations((previous) => [
            incoming,
            ...previous.filter((item) => item.recommendation_id !== incoming.recommendation_id),
          ]);
        }
      } catch {
        setError('Received an invalid Public Traffic metrics event.');
      }
    };
    return () => socket.close();
  }, [trafficSession?.session_id, trafficSession?.processing_status, session]);

  useEffect(() => {
    if (
      !trafficSession ||
      trafficSession.source_type === 'browser_camera' ||
      !['queued', 'processing', 'stopping', 'completed'].includes(trafficSession.processing_status)
    ) {
      return;
    }
    const socket = new WebSocket(
      buildTrafficWebSocketUrl(
        `/sessions/${encodeURIComponent(trafficSession.session_id)}/annotated`,
        session,
      ),
    );
    socket.binaryType = 'blob';
    socket.onmessage = (event) => {
      if (!(event.data instanceof Blob)) return;
      const nextUrl = URL.createObjectURL(event.data);
      if (latestAnnotatedUrlRef.current) URL.revokeObjectURL(latestAnnotatedUrlRef.current);
      latestAnnotatedUrlRef.current = nextUrl;
      setAnnotatedUrl(nextUrl);
    };
    return () => {
      socket.close();
      if (latestAnnotatedUrlRef.current) {
        URL.revokeObjectURL(latestAnnotatedUrlRef.current);
        latestAnnotatedUrlRef.current = null;
      }
      setAnnotatedUrl(null);
    };
  }, [trafficSession?.session_id, trafficSession?.processing_status, trafficSession?.source_type, session]);

  useEffect(() => {
    if (!trafficSession || trafficSession.source_type !== 'uploaded_video' || trafficSession.status !== 'ready') {
      setPreviewUrl(null);
      return;
    }
    const controller = new AbortController();
    let objectUrl: string | null = null;
    fetchTrafficVideo(trafficSession.session_id, session, controller.signal)
      .then((video) => {
        objectUrl = URL.createObjectURL(video);
        setPreviewUrl(objectUrl);
      })
      .catch((reason: unknown) => {
        if (!controller.signal.aborted) {
          setPreviewError(reason instanceof Error ? reason.message : 'Video preview is unavailable.');
        }
      });
    return () => {
      controller.abort();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [trafficSession?.session_id, trafficSession?.status, trafficSession?.source_type, session]);

  const stopCameraCapture = () => {
    if (webcamTimerRef.current !== null) {
      window.clearInterval(webcamTimerRef.current);
      webcamTimerRef.current = null;
    }
    webcamSocketRef.current?.close();
    webcamSocketRef.current = null;
    webcamStreamRef.current?.getTracks().forEach((track) => track.stop());
    webcamStreamRef.current = null;
    if (videoRef.current) videoRef.current.srcObject = null;
    setCameraCapturing(false);
  };

  useEffect(() => () => stopCameraCapture(), []);

  const selectSession = (sessionId: string) => {
    const chosen = trafficSessions.find((item) => item.session_id === sessionId);
    setTrafficSession(chosen ?? null);
    setError(null);
    setPreviewError(null);
  };

  const handleUpload = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!selectedFile) return;
    setUploading(true);
    setError(null);
    setPreviewUrl(null);
    try {
      const created = await uploadTrafficVideo(selectedFile, session);
      setTrafficSession(created);
      setSelectedFile(null);
      await refreshSessions(created.session_id);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Video upload failed.');
    } finally {
      setUploading(false);
    }
  };

  const handleCreateSource = async (sourceType: 'browser_camera' | 'rtsp') => {
    setBusy(true);
    setError(null);
    try {
      const created = await createTrafficSource(
        sourceType === 'rtsp'
          ? { source_type: 'rtsp', name: rtspName, rtsp_url: rtspUrl }
          : { source_type: 'browser_camera', name: 'Browser webcam' },
        session,
      );
      setTrafficSession(created);
      setRtspUrl('');
      setRtspName('');
      await refreshSessions(created.session_id);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not configure the video source.');
    } finally {
      setBusy(false);
    }
  };

  const startWebcamCapture = async (sessionId: string, retry: boolean) => {
    const stream = await navigator.mediaDevices.getUserMedia({ video: true, audio: false });
    webcamStreamRef.current = stream;
    if (videoRef.current) {
      videoRef.current.srcObject = stream;
      await videoRef.current.play();
    }
    if (retry) await retryTrafficProcessing(sessionId, session);
    else await startTrafficProcessing(sessionId, session);
    const socket = new WebSocket(
      buildTrafficWebSocketUrl(`/sessions/${encodeURIComponent(sessionId)}/webcam`, session),
    );
    webcamSocketRef.current = socket;
    socket.onopen = () => {
      setCameraCapturing(true);
      webcamTimerRef.current = window.setInterval(() => {
        const video = videoRef.current;
        if (!video || video.videoWidth === 0 || video.videoHeight === 0 || socket.readyState !== WebSocket.OPEN) {
          return;
        }
        const canvas = document.createElement('canvas');
        canvas.width = video.videoWidth;
        canvas.height = video.videoHeight;
        const context = canvas.getContext('2d');
        if (!context) return;
        context.drawImage(video, 0, 0);
        canvas.toBlob((blob) => {
          if (blob && socket.readyState === WebSocket.OPEN) socket.send(blob);
        }, 'image/jpeg', 0.78);
      }, 250);
    };
    socket.onmessage = (event) => {
      try {
        const message = JSON.parse(String(event.data)) as { type?: string; message?: string };
        if (message.type === 'frame_rejected') {
          setError(message.message ?? 'A webcam frame was rejected.');
        }
      } catch {
        setError('Received an invalid webcam stream response.');
      }
    };
    socket.onerror = () => setError('Webcam stream could not connect to the Public Traffic service.');
    socket.onclose = () => {
      setCameraCapturing(false);
      if (webcamSocketRef.current === socket) {
        webcamSocketRef.current = null;
        if (webcamTimerRef.current !== null) {
          window.clearInterval(webcamTimerRef.current);
          webcamTimerRef.current = null;
        }
        webcamStreamRef.current?.getTracks().forEach((track) => track.stop());
        webcamStreamRef.current = null;
        if (videoRef.current) videoRef.current.srcObject = null;
      }
    };
    stream.getVideoTracks()[0]?.addEventListener('ended', () => {
      void stopTrafficProcessing(sessionId, session).catch((reason: unknown) => {
        setError(reason instanceof Error ? reason.message : 'Server-side webcam processing could not be stopped.');
      });
      stopCameraCapture();
    });
  };

  const handleStart = async (retry = false) => {
    if (!trafficSession) return;
    setBusy(true);
    setError(null);
    try {
      if (trafficSession.source_type === 'browser_camera') {
        await startWebcamCapture(trafficSession.session_id, retry);
      } else if (retry) {
        await retryTrafficProcessing(trafficSession.session_id, session);
      } else {
        await startTrafficProcessing(trafficSession.session_id, session);
      }
      const updated = await fetchTrafficSession(trafficSession.session_id, session);
      setTrafficSession(updated);
      await refreshSessions(updated.session_id);
    } catch (reason) {
      stopCameraCapture();
      setError(reason instanceof Error ? reason.message : 'Could not start traffic processing.');
    } finally {
      setBusy(false);
    }
  };

  const handleStop = async () => {
    if (!trafficSession) return;
    setBusy(true);
    setError(null);
    try {
      const updated = await stopTrafficProcessing(trafficSession.session_id, session);
      setTrafficSession(updated);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not stop traffic processing.');
    } finally {
      stopCameraCapture();
      setBusy(false);
    }
  };

  const saveConfiguration = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!trafficSession) return;
    setBusy(true);
    setError(null);
    try {
      const geometry = JSON.parse(geometryJson) as {
        lanes?: TrafficCameraConfiguration['lanes'];
        counting_lines?: TrafficCameraConfiguration['counting_lines'];
      };
      const scale = metersPerPixel.trim() ? Number(metersPerPixel) : null;
      const existing = trafficSession.camera_configuration;
      const configuration: TrafficCameraConfiguration = {
        name: cameraName.trim() || trafficSession.original_filename,
        junction_name: existing?.junction_name ?? '',
        lanes: geometry.lanes ?? [],
        counting_lines: geometry.counting_lines ?? [],
        meters_per_pixel: scale,
        low_max_vehicles: Number(lowThreshold),
        moderate_max_vehicles: Number(moderateThreshold),
        high_max_vehicles: Number(highThreshold),
        low_occupancy_percent: existing?.low_occupancy_percent ?? 20,
        moderate_occupancy_percent: existing?.moderate_occupancy_percent ?? 40,
        high_occupancy_percent: existing?.high_occupancy_percent ?? 60,
        latitude: existing?.latitude ?? null,
        longitude: existing?.longitude ?? null,
        location_verified: existing?.location_verified ?? false,
      };
      const updated = await updateTrafficCameraConfiguration(
        trafficSession.session_id,
        configuration,
        session,
      );
      setTrafficSession(updated);
      setConfigSavedMessage('Camera configuration saved.');
      setGeometryJson(
        JSON.stringify(
          {
            lanes: updated.camera_configuration?.lanes ?? [],
            counting_lines: updated.camera_configuration?.counting_lines ?? [],
          },
          null,
          2,
        ),
      );
      setDrawMode('off');
      setDraftPoints([]);
    } catch (reason) {
      setConfigSavedMessage(null);
      setError(reason instanceof Error ? reason.message : 'Camera configuration is invalid.');
    } finally {
      setBusy(false);
    }
  };

  const parsedGeometry = (() => {
    try {
      const parsed = JSON.parse(geometryJson) as {
        lanes?: TrafficCameraConfiguration['lanes'];
        counting_lines?: TrafficCameraConfiguration['counting_lines'];
      };
      return {
        lanes: Array.isArray(parsed.lanes) ? parsed.lanes : [],
        counting_lines: Array.isArray(parsed.counting_lines) ? parsed.counting_lines : [],
      };
    } catch {
      return { lanes: [], counting_lines: [] };
    }
  })();

  const handleOverlayClick = (event: React.MouseEvent<SVGSVGElement>) => {
    if (drawMode === 'off') return;
    const rect = event.currentTarget.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return;
    const x = Math.min(1, Math.max(0, Number(((event.clientX - rect.left) / rect.width).toFixed(4))));
    const y = Math.min(1, Math.max(0, Number(((event.clientY - rect.top) / rect.height).toFixed(4))));
    const nextPoint: TrafficPoint = { x, y };
    setConfigSavedMessage(null);
    if (drawMode === 'lane') {
      setDraftPoints((prev) => [...prev, nextPoint]);
    } else if (drawMode === 'line') {
      if (draftPoints.length === 0) {
        setDraftPoints([nextPoint]);
      } else {
        const start = draftPoints[0];
        const nextIndex = parsedGeometry.counting_lines.length + 1;
        const nextLines = [
          ...parsedGeometry.counting_lines,
          {
            line_id: `line-${nextIndex}`,
            start,
            end: nextPoint,
            positive_direction: lineDirection,
          },
        ];
        setGeometryJson(JSON.stringify({ lanes: parsedGeometry.lanes, counting_lines: nextLines }, null, 2));
        setDraftPoints([]);
      }
    } else if (drawMode === 'calibrate') {
      setDraftPoints((prev) => (prev.length >= 2 ? [nextPoint] : [...prev, nextPoint]));
    }
  };

  const finishDraftLane = () => {
    if (draftPoints.length < 3) return;
    const nextIndex = parsedGeometry.lanes.length + 1;
    const nextLanes = [
      ...parsedGeometry.lanes,
      {
        lane_id: `lane-${nextIndex}`,
        label: `Zone ${nextIndex}`,
        polygon: draftPoints,
      },
    ];
    setGeometryJson(JSON.stringify({ lanes: nextLanes, counting_lines: parsedGeometry.counting_lines }, null, 2));
    setDraftPoints([]);
    setConfigSavedMessage(null);
  };

  const calibrationPixelDistance = (() => {
    if (drawMode !== 'calibrate' || draftPoints.length !== 2 || !trafficSession?.video_metadata) return null;
    const { width, height } = trafficSession.video_metadata;
    const dx = (draftPoints[1].x - draftPoints[0].x) * width;
    const dy = (draftPoints[1].y - draftPoints[0].y) * height;
    return Math.hypot(dx, dy);
  })();

  const applyScaleCalibration = () => {
    const meters = Number(knownDistanceMeters);
    if (!calibrationPixelDistance || calibrationPixelDistance <= 0 || !Number.isFinite(meters) || meters <= 0) {
      setError('Click two reference points on the video frame and enter a positive physical distance in meters.');
      return;
    }
    const scale = meters / calibrationPixelDistance;
    setMetersPerPixel(scale.toFixed(6));
    setError(null);
    setConfigSavedMessage(`Scale computed (${scale.toFixed(6)} m/px). Save camera configuration to apply.`);
  };

  const handleAcknowledge = async (recommendationId: string) => {
    try {
      await acknowledgeTrafficRecommendation(recommendationId, session);
      setRecommendations((previous) =>
        previous.map((item) =>
          item.recommendation_id === recommendationId ? { ...item, status: 'acknowledged' } : item,
        ),
      );
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not acknowledge recommendation.');
    }
  };

  const handleDecision = async (
    recommendationId: string,
    decision: 'approved' | 'rejected' | 'resolved',
  ) => {
    try {
      const updated = await decideTrafficRecommendation(recommendationId, decision, session);
      setRecommendations((previous) =>
        previous.map((item) =>
          item.recommendation_id === recommendationId
            ? { ...item, status: decision, decision_by: updated.decision_by }
            : item,
        ),
      );
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : `Could not mark recommendation as ${decision}.`);
    }
  };

  const currentMetric = metrics[metrics.length - 1];
  const isProcessing = trafficSession
    ? ['queued', 'processing', 'stopping'].includes(trafficSession.processing_status)
    : false;
  const retryable = trafficSession
    ? ['failed', 'stopped', 'completed', 'not_started'].includes(trafficSession.processing_status)
    : false;
  const chartValues = metrics.slice(-40);
  const maxTrackCount = Math.max(1, ...chartValues.map((item) => item.visible_tracks));
  const maxQueueCount = Math.max(1, ...chartValues.map((item) => item.queue_length_vehicles ?? 0));
  const congestionCounts = metrics.reduce<Record<string, number>>((acc, item) => {
    acc[item.congestion] = (acc[item.congestion] ?? 0) + 1;
    return acc;
  }, {});
  const inboundCrossings = currentMetric?.line_crossing_counts?.inbound ?? 0;
  const outboundCrossings = currentMetric?.line_crossing_counts?.outbound ?? 0;
  const hasCountingLines = (trafficSession?.camera_configuration?.counting_lines.length ?? 0) > 0;
  const isSpeedCalibrated = trafficSession?.camera_configuration?.meters_per_pixel != null;

  return (
    <section className="h-full overflow-y-auto bg-[#050B14] p-5 md:p-8">
      <div className="mx-auto max-w-7xl space-y-6">
        <header className="flex flex-wrap items-start justify-between gap-4">
          <div className="flex items-start gap-4">
            <div className="rounded-xl border border-cyan-400/25 bg-cyan-400/10 p-3 text-cyan-300">
              <Video className="h-6 w-6" />
            </div>
            <div>
              <p className="text-[10px] font-mono uppercase tracking-[0.24em] text-cyan-300">
                Independent video analytics · Amravati context
              </p>
              <h1 className="mt-1 text-2xl font-semibold text-white">Public Traffic</h1>
              <p className="mt-2 max-w-3xl text-sm text-slate-400">
                Process only videos and camera streams you are authorized to use. No municipal CCTV or live
                Amravati source is connected by default.
              </p>
            </div>
          </div>
          {modelStatus && (
            <div className={`rounded-lg border px-3 py-2 text-xs ${modelStatus.file_present ? 'border-emerald-400/25 text-emerald-200' : 'border-amber-400/25 text-amber-200'}`}>
              {modelStatus.file_present ? 'YOLO model file found · compatibility checked on start' : 'YOLO model file unavailable'}
              <span className="ml-2 text-slate-400">{modelStatus.model_name} · {modelStatus.device}</span>
            </div>
          )}
        </header>

        {session.isReplayMode && (
          <div className="rounded-lg border border-amber-400/25 bg-amber-400/[0.06] p-3 text-xs text-amber-100">
            Public Traffic processing is disabled in offline replay mode; no traffic results are simulated.
          </div>
        )}
        {!session.isReplayMode && modelStatus && !modelStatus.file_present && (
          <div className="rounded-lg border border-amber-400/25 bg-amber-400/[0.06] p-3 text-xs text-amber-100">
            Processing requires a local compatible model at the configured path. Upload and source setup remain
            available, but no detections are generated until the model is installed.
          </div>
        )}
        {error && (
          <div role="alert" className="flex gap-2 rounded-lg border border-red-500/30 bg-red-500/10 p-3 text-xs text-red-200">
            <AlertTriangle className="h-4 w-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        <div className="grid gap-5 xl:grid-cols-[340px_minmax(0,1fr)]">
          <aside className="space-y-5">
            <section className={panelClass}>
              <h2 className="text-sm font-semibold text-white">Video source</h2>
              <label className="mt-3 block text-[11px] text-slate-400" htmlFor="traffic-session">Select session</label>
              <select
                id="traffic-session"
                className={`${fieldClass} mt-1`}
                value={trafficSession?.session_id ?? ''}
                onChange={(event) => selectSession(event.target.value)}
                disabled={cameraCapturing}
              >
                <option value="">Choose an existing session</option>
                {trafficSessions.map((item) => (
                  <option key={item.session_id} value={item.session_id}>
                    {item.original_filename} · {item.source_type} · {item.processing_status}
                  </option>
                ))}
              </select>
              <form onSubmit={handleUpload} className="mt-4 space-y-3 border-t border-[#1B2C42] pt-4">
                <label className="block text-[11px] text-slate-400" htmlFor="traffic-file">Upload MP4</label>
                <input
                  id="traffic-file"
                  type="file"
                  accept="video/mp4,.mp4"
                  className={`${fieldClass} file:mr-2 file:border-0 file:bg-transparent file:text-cyan-300`}
                  onChange={(event) => setSelectedFile(event.target.files?.[0] ?? null)}
                />
                <button type="submit" className={`${buttonClass} w-full`} disabled={!selectedFile || uploading || session.isReplayMode}>
                  <Upload className="h-4 w-4" />
                  {uploading ? 'Uploading and validating…' : 'Upload and validate'}
                </button>
                <p className="text-[10px] leading-4 text-slate-500">MP4 only. Temporary raw-video retention is configurable.</p>
              </form>
              <div className="mt-4 space-y-3 border-t border-[#1B2C42] pt-4">
                <button
                  type="button"
                  className={`${buttonClass} w-full`}
                  disabled={busy || session.isReplayMode}
                  onClick={() => void handleCreateSource('browser_camera')}
                >
                  <Camera className="h-4 w-4" />
                  Configure browser webcam
                </button>
                <form
                  className="space-y-2"
                  onSubmit={(event) => {
                    event.preventDefault();
                    void handleCreateSource('rtsp');
                  }}
                >
                  <label className="block text-[11px] text-slate-400" htmlFor="rtsp-name">Authorized RTSP source</label>
                  <input id="rtsp-name" className={fieldClass} value={rtspName} onChange={(event) => setRtspName(event.target.value)} placeholder="Camera label" required />
                  <input id="rtsp-url" type="password" autoComplete="off" className={fieldClass} value={rtspUrl} onChange={(event) => setRtspUrl(event.target.value)} placeholder="rtsp://… (encrypted at rest)" required />
                  <button type="submit" className={`${buttonClass} w-full`} disabled={busy || session.isReplayMode}>
                    Save encrypted RTSP source
                  </button>
                  <p className="text-[10px] leading-4 text-slate-500">Credentials are encrypted using the configured server key and never returned by the API.</p>
                </form>
              </div>
            </section>

            <section className={panelClass}>
              <div className="flex items-center gap-2">
                <Clock3 className="h-4 w-4 text-cyan-300" />
                <h2 className="text-sm font-semibold text-white">Session & processing</h2>
              </div>
              {trafficSession ? (
                <>
                  <dl className="mt-3 space-y-2 text-xs">
                    <div><dt className="text-slate-500">Source</dt><dd className="mt-0.5 break-all text-slate-200">{trafficSession.original_filename} · {trafficSession.source_type}</dd></div>
                    <div><dt className="text-slate-500">Status</dt><dd className="mt-0.5 capitalize text-cyan-200">{trafficSession.status} / {trafficSession.processing_status}</dd></div>
                    <div><dt className="text-slate-500">Session ID</dt><dd className="mt-0.5 break-all font-mono text-slate-300">{trafficSession.session_id}</dd></div>
                    {trafficSession.video_metadata && (
                      <div><dt className="text-slate-500">Video</dt><dd className="mt-0.5 text-slate-200">{trafficSession.video_metadata.width} × {trafficSession.video_metadata.height} · {trafficSession.video_metadata.frame_rate.toFixed(2)} fps · {formatDuration(trafficSession.video_metadata.duration_seconds)} · {formatBytes(trafficSession.file_size_bytes)}</dd></div>
                    )}
                    {trafficSession.processing_error && (
                      <div className="text-red-300">{trafficSession.processing_error}</div>
                    )}
                  </dl>
                  <p className="mt-3 text-[11px] leading-4 text-slate-400">{trafficSession.message}</p>
                  <div className="mt-4 flex flex-wrap gap-2">
                    {!isProcessing && retryable && (
                      <button className={buttonClass} disabled={busy || session.isReplayMode} onClick={() => void handleStart(trafficSession.processing_status !== 'not_started')}>
                        {trafficSession.processing_status === 'not_started' ? <Play className="h-4 w-4" /> : <RefreshCw className="h-4 w-4" />}
                        {trafficSession.processing_status === 'not_started' ? 'Start analysis' : 'Retry analysis'}
                      </button>
                    )}
                    {isProcessing && (
                      <button className="inline-flex items-center gap-2 rounded-lg border border-red-400/30 px-3 py-2 text-xs text-red-200" disabled={busy} onClick={() => void handleStop()}>
                        <CircleStop className="h-4 w-4" />Stop processing
                      </button>
                    )}
                  </div>
                </>
              ) : (
                <p className="mt-3 text-xs text-slate-500">Choose or create a source to begin.</p>
              )}
            </section>

            {trafficSession && (
              <form onSubmit={(event) => void saveConfiguration(event)} className={`${panelClass} space-y-3`}>
                <h2 className="text-sm font-semibold text-white">Camera geometry & calibration</h2>
                <label className="block text-[11px] text-slate-400" htmlFor="camera-name">Camera label</label>
                <input id="camera-name" className={fieldClass} value={cameraName} onChange={(event) => setCameraName(event.target.value)} />
                <label className="block text-[11px] text-slate-400" htmlFor="meters-per-pixel">Meters per pixel (optional)</label>
                <input id="meters-per-pixel" className={fieldClass} type="number" min="0" step="any" value={metersPerPixel} onChange={(event) => setMetersPerPixel(event.target.value)} placeholder="Leave empty until calibrated" />
                <div className="grid grid-cols-3 gap-2">
                  <label className="text-[10px] text-slate-400">Low max
                    <input className={`${fieldClass} mt-1`} type="number" min="0" value={lowThreshold} onChange={(event) => setLowThreshold(event.target.value)} />
                  </label>
                  <label className="text-[10px] text-slate-400">Moderate max
                    <input className={`${fieldClass} mt-1`} type="number" min="1" value={moderateThreshold} onChange={(event) => setModerateThreshold(event.target.value)} />
                  </label>
                  <label className="text-[10px] text-slate-400">High max
                    <input className={`${fieldClass} mt-1`} type="number" min="2" value={highThreshold} onChange={(event) => setHighThreshold(event.target.value)} />
                  </label>
                </div>
                <p className="text-[10px] leading-4 text-slate-500">Congestion thresholds are operator-configured heuristics, not calibrated municipal standards.</p>
                <label className="block text-[11px] text-slate-400" htmlFor="traffic-geometry">Lane polygons and counting lines (normalized 0–1 coordinates)</label>
                <textarea id="traffic-geometry" className={`${fieldClass} min-h-40 font-mono`} value={geometryJson} onChange={(event) => setGeometryJson(event.target.value)} spellCheck={false} />
                <p className="text-[10px] leading-4 text-slate-500">Enter only measured camera geometry. No lane coordinates or physical scale are assumed.</p>
                {configSavedMessage && (
                  <p className="rounded-md border border-emerald-400/25 bg-emerald-400/[0.06] px-2 py-1.5 text-[10px] text-emerald-200">{configSavedMessage}</p>
                )}
                <button type="submit" className={buttonClass} disabled={busy || isProcessing}>
                  <Save className="h-4 w-4" />Save camera configuration
                </button>
              </form>
            )}
          </aside>

          <div className="space-y-5">
            <section className={panelClass}>
              <div className="flex items-center justify-between gap-3">
                <div className="flex items-center gap-2">
                  <Gauge className="h-4 w-4 text-cyan-300" />
                  <h2 className="text-sm font-semibold text-white">Live traffic analytics</h2>
                </div>
                {currentMetric && <span className="text-[10px] text-slate-500">Updated {new Date(currentMetric.timestamp).toLocaleTimeString()}</span>}
              </div>
              {currentMetric ? (
                <>
                  <div className="mt-4 grid grid-cols-2 gap-3 md:grid-cols-4">
                    <MetricCard label="Tracked now" value={String(currentMetric.visible_tracks)} />
                    <MetricCard label="Unique tracks" value={String(currentMetric.unique_tracked_vehicles)} />
                    <MetricCard label="Queue (est. stopped)" value={currentMetric.queue_length_vehicles === null ? 'Unavailable' : String(currentMetric.queue_length_vehicles)} />
                    <MetricCard
                      label={currentMetric.congestion_provisional ? 'Congestion (provisional)' : 'Congestion'}
                      value={currentMetric.congestion.replace('_', ' ')}
                    />
                    <MetricCard label="Inbound / min" value={currentMetric.inbound_flow_per_minute === null ? 'Unavailable' : currentMetric.inbound_flow_per_minute.toFixed(1)} />
                    <MetricCard label="Outbound / min" value={currentMetric.outbound_flow_per_minute === null ? 'Unavailable' : currentMetric.outbound_flow_per_minute.toFixed(1)} />
                    <MetricCard label="Stopped" value={String(currentMetric.stopped_vehicles)} />
                    <MetricCard
                      label={isSpeedCalibrated ? 'Mean speed (est.)' : 'Mean speed (uncalibrated)'}
                      value={
                        !isSpeedCalibrated
                          ? 'Uncalibrated'
                          : currentMetric.average_speed_kmh === null
                            ? 'No sample'
                            : `${currentMetric.average_speed_kmh.toFixed(1)} km/h`
                      }
                    />
                  </div>
                  {hasCountingLines && (
                    <div className="mt-3 flex flex-wrap gap-2 text-[11px] text-slate-300" aria-label="Directional crossing totals">
                      <span className="rounded-md bg-[#101E2F] px-2 py-1">Inbound crossings: {inboundCrossings}</span>
                      <span className="rounded-md bg-[#101E2F] px-2 py-1">Outbound crossings: {outboundCrossings}</span>
                      <span className="rounded-md bg-[#101E2F] px-2 py-1">Total crossings: {inboundCrossings + outboundCrossings}</span>
                      {Object.entries(currentMetric.line_crossings_by_line ?? {}).map(([lineId, dirs]) => (
                        <span key={lineId} className="rounded-md bg-[#101E2F] px-2 py-1">
                          {lineId}: in {dirs.inbound ?? 0} / out {dirs.outbound ?? 0}
                        </span>
                      ))}
                      {Object.entries(currentMetric.line_crossings_by_class ?? {}).map(([vehicleClass, count]) => (
                        <span key={`cross-${vehicleClass}`} className="rounded-md bg-[#101E2F] px-2 py-1 capitalize">
                          {vehicleClass}: {count} crossed
                        </span>
                      ))}
                    </div>
                  )}
                  <div className="mt-5 grid gap-4 md:grid-cols-2">
                    <div>
                      <p className="mb-2 text-[11px] text-slate-400">Visible tracked vehicles per analytics sample</p>
                      {chartValues.length ? (
                        <div className="flex h-28 items-end gap-1 rounded-lg bg-[#050D18] p-2" role="img" aria-label="Tracked vehicles across recent traffic samples">
                          {chartValues.map((sample) => (
                            <div
                              key={sample.timestamp}
                              title={`${new Date(sample.timestamp).toLocaleTimeString()}: ${sample.visible_tracks} visible tracks`}
                              className="min-w-1 flex-1 rounded-t bg-cyan-400/80"
                              style={{ height: `${Math.max(3, (sample.visible_tracks / maxTrackCount) * 100)}%` }}
                            />
                          ))}
                        </div>
                      ) : (
                        <p className="rounded-lg bg-[#050D18] p-4 text-xs text-slate-500">No analytics samples yet.</p>
                      )}
                    </div>
                    <div>
                      <p className="mb-2 text-[11px] text-slate-400">Estimated queue history (stopped vehicles in lanes)</p>
                      {chartValues.some((sample) => sample.queue_length_vehicles !== null) ? (
                        <div className="flex h-28 items-end gap-1 rounded-lg bg-[#050D18] p-2" role="img" aria-label="Estimated queue length across recent traffic samples">
                          {chartValues.map((sample) => {
                            const val = sample.queue_length_vehicles ?? 0;
                            return (
                              <div
                                key={`q-${sample.timestamp}`}
                                title={`${new Date(sample.timestamp).toLocaleTimeString()}: ${val} queued`}
                                className="min-w-1 flex-1 rounded-t bg-amber-400/80"
                                style={{ height: `${Math.max(3, (val / maxQueueCount) * 100)}%` }}
                              />
                            );
                          })}
                        </div>
                      ) : (
                        <p className="flex h-28 items-center justify-center rounded-lg bg-[#050D18] p-4 text-center text-xs text-slate-500">
                          Configure lane polygons to track queue history.
                        </p>
                      )}
                    </div>
                  </div>
                  <p className="mt-3 text-[10px] leading-4 text-slate-500">
                    {currentMetric.congestion_basis} · {currentMetric.model_name} · actual inference results, not replay data.
                    Auto-rickshaws and other classes outside the model mapping are not reported.
                  </p>
                  {(currentMetric.inbound_flow_per_minute === null || currentMetric.outbound_flow_per_minute === null) && (
                    <p className="mt-2 text-[10px] leading-4 text-slate-500">
                      Configure a camera counting line to measure directional traffic flow.
                    </p>
                  )}
                  {Object.keys(currentMetric.lane_occupancy_percent).length > 0 && (
                    <div className="mt-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-3 text-[11px] text-slate-300">
                      {Object.entries(currentMetric.lane_occupancy_percent).map(([lane, occupancy]) => (
                        <div key={lane} className="rounded-md border border-[#1B2C42] bg-[#101E2F] px-3 py-2">
                          <div className="flex items-center justify-between font-medium text-slate-100">
                            <span>{lane}</span>
                            <span className="capitalize text-cyan-200">{(currentMetric.lane_congestion?.[lane] ?? 'unavailable').replace('_', ' ')}</span>
                          </div>
                          <div className="mt-1 text-[10px] text-slate-400">
                            Vehicles: {currentMetric.lane_counts[lane] ?? 0} · Queue (est.): {currentMetric.lane_queue_lengths?.[lane] ?? 0} · Occupancy: {occupancy.toFixed(1)}%
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                  <div className="mt-3 flex flex-wrap gap-2 text-[11px] text-slate-300" aria-label="Unique tracked vehicle counts by class">
                    {Object.entries(currentMetric.vehicle_counts_by_class).map(([vehicleClass, count]) => (
                      <span key={vehicleClass} className="rounded-md bg-[#101E2F] px-2 py-1 capitalize">
                        {vehicleClass}: {count} unique tracked
                      </span>
                    ))}
                    {Object.entries(congestionCounts).map(([level, count]) => (
                      <span key={`hist-${level}`} className="rounded-md bg-[#0B1726] px-2 py-1 capitalize text-slate-400">
                        {level.replace('_', ' ')}: {count} samples
                      </span>
                    ))}
                  </div>
                  {forecast && (
                    <div className="mt-3 rounded-lg border border-[#1B2C42] bg-[#050D18] p-3 text-[11px]">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="font-medium text-slate-200">Forecast status</span>
                        <span className={forecast.available ? 'text-emerald-300' : 'text-amber-200'}>
                          {forecast.available ? 'Available (linear estimate)' : 'Unavailable'}
                        </span>
                      </div>
                      <p className="mt-1 text-[10px] text-slate-400">
                        {forecast.reason}
                        {typeof forecast.observations === 'number' && typeof forecast.minimum_observations === 'number'
                          ? ` Observed ${forecast.observations}/${forecast.minimum_observations} samples`
                          : ''}
                        {typeof forecast.span_seconds === 'number' && typeof forecast.minimum_span_seconds === 'number'
                          ? ` (${(forecast.span_seconds / 60).toFixed(1)} / ${(forecast.minimum_span_seconds / 60).toFixed(0)} min span).`
                          : ''}
                      </p>
                      {forecast.available && typeof forecast.mae === 'number' && typeof forecast.rmse === 'number' && (
                        <p className="mt-1 text-[10px] text-cyan-200">
                          MAE: {forecast.mae.toFixed(2)} · RMSE: {forecast.rmse.toFixed(2)} · Next horizon: {forecast.forecast?.map((pt) => pt.predicted_visible_tracks.toFixed(1)).join(', ')}
                        </p>
                      )}
                    </div>
                  )}
                </>
              ) : (
                <p className="mt-3 text-xs text-slate-500">Analytics appear only after actual video inference begins. No counts are fabricated.</p>
              )}
            </section>

            <section className={panelClass}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <Video className="h-4 w-4 text-cyan-300" />
                  <h2 className="text-sm font-semibold text-white">Video source and annotated output</h2>
                </div>
                {!cameraCapturing && !annotatedUrl && previewUrl && !isProcessing && (
                  <div className="flex flex-wrap items-center gap-1.5 text-[10px]">
                    {(['off', 'lane', 'line', 'calibrate'] as const).map((mode) => (
                      <button
                        key={mode}
                        type="button"
                        onClick={() => { setDrawMode(mode); setDraftPoints([]); }}
                        className={`rounded-md border px-2 py-1 capitalize ${drawMode === mode ? 'border-cyan-400 bg-cyan-400/15 text-cyan-200' : 'border-[#26384D] text-slate-400 hover:text-slate-200'}`}
                      >
                        {mode === 'off' ? 'View' : mode === 'lane' ? 'Draw lane' : mode === 'line' ? 'Draw line' : 'Calibrate scale'}
                      </button>
                    ))}
                    {drawMode === 'line' && (
                      <button
                        type="button"
                        onClick={() => setLineDirection((d) => (d === 'inbound' ? 'outbound' : 'inbound'))}
                        className="rounded-md border border-amber-400/30 px-2 py-1 text-amber-200"
                      >
                        + {lineDirection}
                      </button>
                    )}
                    {drawMode === 'lane' && draftPoints.length >= 3 && (
                      <button
                        type="button"
                        onClick={finishDraftLane}
                        className="rounded-md bg-emerald-400 px-2 py-1 font-semibold text-slate-950"
                      >
                        Finish lane ({draftPoints.length})
                      </button>
                    )}
                    {drawMode !== 'off' && draftPoints.length > 0 && (
                      <button
                        type="button"
                        onClick={() => setDraftPoints([])}
                        className="rounded-md border border-red-400/30 px-2 py-1 text-red-200"
                      >
                        Clear draft
                      </button>
                    )}
                  </div>
                )}
              </div>
              {drawMode === 'calibrate' && !annotatedUrl && previewUrl && (
                <div className="mt-3 flex flex-wrap items-center gap-2 rounded-lg border border-cyan-400/20 bg-[#050D18] p-2.5 text-[11px] text-slate-300">
                  <span>Click 2 points of a known ground distance on the video.</span>
                  {calibrationPixelDistance !== null && (
                    <>
                      <span className="text-cyan-200">{calibrationPixelDistance.toFixed(1)} px</span>
                      <input
                        type="number"
                        min="0"
                        step="any"
                        placeholder="Known meters"
                        className="w-28 rounded border border-[#26384D] bg-[#081322] px-2 py-1 text-xs text-white"
                        value={knownDistanceMeters}
                        onChange={(event) => setKnownDistanceMeters(event.target.value)}
                      />
                      <button type="button" onClick={applyScaleCalibration} className="rounded bg-cyan-400 px-2 py-1 font-semibold text-slate-950">
                        Apply scale
                      </button>
                    </>
                  )}
                </div>
              )}
              <video
                ref={videoRef}
                autoPlay
                muted
                playsInline
                className={cameraCapturing ? 'mt-4 max-h-[480px] w-full rounded-lg bg-black object-contain' : 'hidden'}
              />
              {!cameraCapturing && annotatedUrl && (
                <img src={annotatedUrl} alt="YOLO and ByteTrack annotated traffic frame" className="mt-4 max-h-[480px] w-full rounded-lg bg-black object-contain" />
              )}
              {!cameraCapturing && !annotatedUrl && previewUrl && (
                <div
                  className="relative mx-auto mt-4 w-full overflow-hidden rounded-lg bg-black"
                  style={
                    trafficSession?.video_metadata
                      ? {
                          aspectRatio: `${trafficSession.video_metadata.width} / ${trafficSession.video_metadata.height}`,
                          maxWidth: `${(480 * trafficSession.video_metadata.width) / trafficSession.video_metadata.height}px`,
                        }
                      : undefined
                  }
                >
                  <video className="block h-full w-full object-contain" src={previewUrl} controls />
                  {(drawMode !== 'off' || parsedGeometry.lanes.length > 0 || parsedGeometry.counting_lines.length > 0) && (
                    <svg
                      viewBox="0 0 100 100"
                      preserveAspectRatio="none"
                      onClick={handleOverlayClick}
                      className={`absolute inset-0 h-full w-full ${drawMode === 'off' ? 'pointer-events-none' : 'cursor-crosshair'}`}
                    >
                      {parsedGeometry.lanes.map((lane) => (
                        <polygon
                          key={lane.lane_id}
                          points={lane.polygon.map((p) => `${p.x * 100},${p.y * 100}`).join(' ')}
                          fill="rgba(56,189,248,0.14)"
                          stroke="rgba(56,189,248,0.9)"
                          strokeWidth="0.4"
                        />
                      ))}
                      {parsedGeometry.counting_lines.map((line) => (
                        <line
                          key={line.line_id}
                          x1={line.start.x * 100}
                          y1={line.start.y * 100}
                          x2={line.end.x * 100}
                          y2={line.end.y * 100}
                          stroke="rgba(250,204,21,0.95)"
                          strokeWidth="0.6"
                        />
                      ))}
                      {drawMode === 'lane' && draftPoints.length >= 2 && (
                        <polyline
                          points={draftPoints.map((p) => `${p.x * 100},${p.y * 100}`).join(' ')}
                          fill="rgba(52,211,153,0.15)"
                          stroke="rgba(52,211,153,0.95)"
                          strokeWidth="0.5"
                        />
                      )}
                      {drawMode === 'calibrate' && draftPoints.length === 2 && (
                        <line
                          x1={draftPoints[0].x * 100}
                          y1={draftPoints[0].y * 100}
                          x2={draftPoints[1].x * 100}
                          y2={draftPoints[1].y * 100}
                          stroke="rgba(244,114,182,0.95)"
                          strokeWidth="0.6"
                        />
                      )}
                      {draftPoints.map((pt, index) => (
                        <circle
                          key={`draft-${index}`}
                          cx={pt.x * 100}
                          cy={pt.y * 100}
                          r="0.9"
                          fill="#f8fafc"
                        />
                      ))}
                    </svg>
                  )}
                </div>
              )}
              {!cameraCapturing && !annotatedUrl && !previewUrl && (
                <p className="mt-3 text-xs text-slate-500">{previewError ?? 'Select a validated upload or start a camera session to view video.'}</p>
              )}
              {trafficSession?.processing_status === 'not_started' && (
                <div className="mt-4 rounded-lg border border-amber-400/20 bg-[#111722] p-3 text-xs leading-5 text-amber-100">
                  AI vehicle detection has not yet run. No counts, queue estimates, congestion classification or recommendations are available.
                </div>
              )}
              {cameraCapturing && (
                <button type="button" className="mt-3 inline-flex items-center gap-2 rounded-lg border border-red-400/30 px-3 py-2 text-xs text-red-200" onClick={stopCameraCapture}>
                  <CircleStop className="h-4 w-4" />Stop local camera capture
                </button>
              )}
            </section>

            <section className={panelClass}>
              <div className="flex items-center gap-2">
                <CheckCircle2 className="h-4 w-4 text-cyan-300" />
                <h2 className="text-sm font-semibold text-white">Operator recommendations</h2>
              </div>
              {recommendations.length ? (
                <div className="mt-3 space-y-3">
                  {recommendations.map((item) => (
                    <article key={item.recommendation_id} className="rounded-lg border border-[#26384D] bg-[#050D18] p-3">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="text-xs font-semibold capitalize text-amber-200">{item.severity} · {item.status}</span>
                        <span className="text-[10px] text-slate-500">{new Date(item.timestamp).toLocaleString()} · {item.evidence_level} evidence</span>
                      </div>
                      <p className="mt-2 text-xs text-slate-200">{item.reason}</p>
                      <p className="mt-1 text-xs text-slate-400">{item.suggested_action}</p>
                      {item.decision_by && (
                        <p className="mt-1 text-[10px] text-slate-500">Decision by {item.decision_by}</p>
                      )}
                      <div className="mt-3 flex flex-wrap gap-2">
                        {(item.status === 'open' || item.status === 'pending') && (
                          <>
                            <button type="button" className="rounded-md border border-cyan-400/30 px-2 py-1 text-[10px] text-cyan-200" onClick={() => void handleAcknowledge(item.recommendation_id)}>
                              Acknowledge
                            </button>
                            <button type="button" className="rounded-md border border-emerald-400/30 px-2 py-1 text-[10px] text-emerald-200" onClick={() => void handleDecision(item.recommendation_id, 'approved')}>
                              Approve
                            </button>
                            <button type="button" className="rounded-md border border-red-400/30 px-2 py-1 text-[10px] text-red-200" onClick={() => void handleDecision(item.recommendation_id, 'rejected')}>
                              Reject
                            </button>
                          </>
                        )}
                        {(item.status === 'approved' || item.status === 'acknowledged') && (
                          <button type="button" className="rounded-md border border-emerald-400/30 px-2 py-1 text-[10px] text-emerald-200" onClick={() => void handleDecision(item.recommendation_id, 'resolved')}>
                            Resolve
                          </button>
                        )}
                      </div>
                    </article>
                  ))}
                </div>
              ) : (
                <p className="mt-3 text-xs text-slate-500">No rule-based recommendations have been produced from this session.</p>
              )}
              <p className="mt-3 text-[10px] leading-4 text-slate-500">Recommendations are advisory and do not actuate traffic signals. Forecasting is unavailable until sufficient timestamped history exists.</p>
            </section>
          </div>
        </div>
        <footer className="flex gap-2 rounded-lg border border-amber-400/15 bg-amber-400/[0.03] p-3 text-[10px] leading-4 text-slate-400">
          <AlertTriangle className="h-4 w-4 shrink-0 text-amber-300" />
          Traffic footage can contain identifiable people and vehicles. Face/license-plate blurring is not implemented; use authorized footage and configure temporary retention before deployment.
        </footer>
      </div>
    </section>
  );
};

const MetricCard: React.FC<{ label: string; value: string }> = ({ label, value }) => (
  <div className="rounded-lg border border-[#1B2C42] bg-[#050D18] p-3">
    <p className="text-[10px] uppercase tracking-wide text-slate-500">{label}</p>
    <p className="mt-1 truncate text-sm font-semibold capitalize text-white">{value}</p>
  </div>
);
