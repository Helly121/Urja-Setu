/**
 * CinematicEarth — 2.5D interactive Three.js India energy & edge-AI mesh for the landing page.
 *
 * Implements:
 *  - Clean India-only map silhouette with state boundaries (no global sphere/earth backdrop)
 *  - Restrained cyan grid-intelligence nodes and elevated transmission corridors
 *  - Responsive auto-framing and gentle interactive orbit
 *  - Smooth zoom-in transition into India on "Explore Fabric" / dashboard launch
 */

import {
  useEffect,
  useRef,
  useState,
  useImperativeHandle,
  forwardRef,
  useCallback,
} from 'react';
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { latLngToPlanar } from '../../utils/geoProjection';
import { REGIONAL_GRID_NODES, TRANSMISSION_CORRIDORS } from '../../constants/gridData';
import { preloadGeoData } from '../../utils/geoCache';
import { RotateCcw } from 'lucide-react';

// ─── Constants ────────────────────────────────────────────────────────────────
const PLANAR_SCALE = 2.4;
const CAM_FOV = 50;
const CAM_APPROACH_Z = 28;
const INDIA_HALF_WIDTH = 36;
const INDIA_HALF_HEIGHT = 39;

type Coordinate2D = [number, number];
type PolygonRings = Coordinate2D[][];

interface GeoData {
  type: string;
  features: Array<{
    type: string;
    properties: Record<string, string | undefined>;
    geometry: { type: 'Polygon' | 'MultiPolygon'; coordinates: unknown };
  }>;
}

export interface CinematicEarthHandle {
  enterGrid: (onComplete: () => void) => void;
}

interface Props {
  onEnterComplete?: () => void;
}

// ─── Helpers ──────────────────────────────────────────────────────────────────
function easeInOutCubic(t: number): number {
  return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
}

function easeInCubic(t: number): number {
  return t * t * t;
}

function computeFitCameraZ(width: number, height: number): number {
  const aspect = Math.max(0.5, width / Math.max(1, height));
  const halfTan = Math.tan(((CAM_FOV * Math.PI) / 180) / 2);
  const distH = INDIA_HALF_HEIGHT / 0.80 / halfTan;
  const distW = INDIA_HALF_WIDTH / 0.80 / (halfTan * aspect);
  return Math.max(distH, distW);
}

function createPlanarCorridorCurve(
  start: THREE.Vector3,
  end: THREE.Vector3,
  elevation: number = 3.5,
): THREE.QuadraticBezierCurve3 {
  const mid = new THREE.Vector3().addVectors(start, end).multiplyScalar(0.5);
  const dist = start.distanceTo(end);
  const actualElevation = elevation * Math.min(Math.max(dist / 20, 0.45), 1.8);
  mid.z += actualElevation;
  return new THREE.QuadraticBezierCurve3(start, mid, end);
}

// ─── Component ────────────────────────────────────────────────────────────────
export const CinematicEarth = forwardRef<CinematicEarthHandle, Props>(
  ({ onEnterComplete }, ref) => {
    const containerRef = useRef<HTMLDivElement>(null);
    const canvasRef = useRef<HTMLCanvasElement>(null);
    const overlayRef = useRef<HTMLDivElement>(null);
    const animFrameIdRef = useRef<number | null>(null);
    const controlsRef = useRef<OrbitControls | null>(null);
    const cameraRef = useRef<THREE.PerspectiveCamera | null>(null);
    const rendererRef = useRef<THREE.WebGLRenderer | null>(null);
    const indiaGroupRef = useRef<THREE.Group | null>(null);

    const [webGLError, setWebGLError] = useState(false);
    const [loading, setLoading] = useState(true);

    const onEnterCompleteRef = useRef(onEnterComplete);
    useEffect(() => {
      onEnterCompleteRef.current = onEnterComplete;
    }, [onEnterComplete]);

    const approachRef = useRef<{
      active: boolean;
      startTime: number;
      duration: number;
      startCamPos: THREE.Vector3;
      targetCamPos: THREE.Vector3;
      startRotX: number;
      startRotY: number;
      onComplete: () => void;
    } | null>(null);

    const prefersReducedMotion =
      typeof window !== 'undefined'
        ? window.matchMedia('(prefers-reduced-motion: reduce)').matches
        : false;

    const setOverlayDOM = useCallback((opacity: number) => {
      const el = overlayRef.current;
      if (!el) return;
      el.style.opacity = String(opacity);
      el.style.display = opacity > 0.001 ? 'block' : 'none';
    }, []);

    useImperativeHandle(ref, () => ({
      enterGrid(onComplete: () => void) {
        if (approachRef.current?.active) return;
        const camera = cameraRef.current;
        const controls = controlsRef.current;
        const indiaGroup = indiaGroupRef.current;

        if (!camera || !controls || !indiaGroup) {
          onComplete();
          return;
        }

        if (prefersReducedMotion) {
          setOverlayDOM(1);
          setTimeout(onComplete, 350);
          return;
        }

        controls.enabled = false;
        approachRef.current = {
          active: true,
          startTime: performance.now(),
          duration: 1600,
          startCamPos: camera.position.clone(),
          targetCamPos: new THREE.Vector3(0, 0, CAM_APPROACH_Z),
          startRotX: indiaGroup.rotation.x,
          startRotY: indiaGroup.rotation.y,
          onComplete,
        };
      },
    }));

    const handleResetToIndia = useCallback(() => {
      const cam = cameraRef.current;
      const ctrl = controlsRef.current;
      const indiaGroup = indiaGroupRef.current;
      const container = containerRef.current;
      if (!cam || !ctrl || !indiaGroup || !container) return;

      const fitZ = computeFitCameraZ(container.clientWidth || 800, container.clientHeight || 600);
      cam.position.set(0, 0, fitZ);
      cam.up.set(0, 1, 0);
      indiaGroup.rotation.set(0, 0, 0);
      ctrl.target.set(0, 0, 0);
      ctrl.enabled = true;
      ctrl.update();
      approachRef.current = null;
      setOverlayDOM(0);
    }, [setOverlayDOM]);

    // ── Main Three.js setup (India-only mesh) ────────────────────────────────
    useEffect(() => {
      const container = containerRef.current;
      const canvas = canvasRef.current;
      if (!container || !canvas) return;

      const width = container.clientWidth || 800;
      const height = container.clientHeight || 600;
      const initialZ = computeFitCameraZ(width, height);

      let renderer: THREE.WebGLRenderer;
      try {
        renderer = new THREE.WebGLRenderer({
          canvas,
          antialias: true,
          alpha: true,
          powerPreference: 'high-performance',
        });
      } catch (e) {
        console.error('WebGL init failed:', e);
        setTimeout(() => {
          setWebGLError(true);
          setLoading(false);
        }, 0);
        return;
      }

      renderer.setSize(width, height);
      renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
      renderer.toneMapping = THREE.ACESFilmicToneMapping;
      renderer.toneMappingExposure = 1.25;
      rendererRef.current = renderer;

      const scene = new THREE.Scene();

      const camera = new THREE.PerspectiveCamera(CAM_FOV, width / height, 0.1, 1000);
      cameraRef.current = camera;
      camera.position.set(0, 0, initialZ);
      camera.up.set(0, 1, 0);

      const controls = new OrbitControls(camera, canvas);
      controls.enableDamping = true;
      controls.dampingFactor = 0.05;
      controls.rotateSpeed = 0.45;
      controls.zoomSpeed = 0.6;
      controls.enablePan = false;
      controls.minDistance = 42;
      controls.maxDistance = 240;
      controls.minPolarAngle = Math.PI * 0.25;
      controls.maxPolarAngle = Math.PI * 0.75;
      controls.minAzimuthAngle = -Math.PI * 0.35;
      controls.maxAzimuthAngle = Math.PI * 0.35;
      controls.target.set(0, 0, 0);
      controlsRef.current = controls;

      let userInteracting = false;
      const onControlStart = () => {
        userInteracting = true;
      };
      const onControlEnd = () => {
        userInteracting = false;
      };
      controls.addEventListener('start', onControlStart);
      controls.addEventListener('end', onControlEnd);

      // Lighting
      scene.add(new THREE.AmbientLight(0x0f2544, 2.2));
      const keyLight = new THREE.DirectionalLight(0xe0f2fe, 2.8);
      keyLight.position.set(-40, 60, 120);
      scene.add(keyLight);
      const rimLight = new THREE.DirectionalLight(0x38bdf8, 1.8);
      rimLight.position.set(60, -30, 80);
      scene.add(rimLight);
      const approachLight = new THREE.PointLight(0x38bdf8, 0, 140);
      approachLight.position.set(0, 0, 35);
      scene.add(approachLight);

      const indiaGroup = new THREE.Group();
      indiaGroupRef.current = indiaGroup;
      scene.add(indiaGroup);

      const pulsingRings: THREE.Mesh[] = [];
      const flowParticles: Array<{
        curve: THREE.Curve<THREE.Vector3>;
        mesh: THREE.Mesh;
        speed: number;
        offset: number;
      }> = [];

      // Load only India state geometries (no globe/world geometry)
      preloadGeoData()
        .then(([indiaData]) => {
          const fillMaterial = new THREE.MeshPhongMaterial({
            color: 0x0b223d,
            emissive: 0x061529,
            emissiveIntensity: 0.7,
            shininess: 18,
            transparent: true,
            opacity: 0.85,
            side: THREE.DoubleSide,
          });
          const borderMaterial = new THREE.LineBasicMaterial({
            color: 0x38bdf8,
            transparent: true,
            opacity: 0.82,
          });

          if ((indiaData as GeoData)?.features) {
            (indiaData as GeoData).features.forEach((feat) => {
              const geom = feat.geometry;
              const polys: PolygonRings[] =
                geom.type === 'Polygon'
                  ? [geom.coordinates as unknown as PolygonRings]
                  : (geom.coordinates as unknown as PolygonRings[]);

              polys.forEach((poly) => {
                if (!poly[0] || poly[0].length < 4) return;

                const outerRing: Coordinate2D[] = [...poly[0]];
                if (outerRing.length > 1) {
                  const first = outerRing[0];
                  const last = outerRing[outerRing.length - 1];
                  if (first[0] === last[0] && first[1] === last[1]) {
                    outerRing.pop();
                  }
                }
                if (outerRing.length < 3) return;

                // Clean holes
                const cleanedHoles: Coordinate2D[][] = [];
                poly.slice(1).forEach((h) => {
                  const hClean = [...h];
                  if (hClean.length > 1) {
                    const first = hClean[0];
                    const last = hClean[hClean.length - 1];
                    if (first[0] === last[0] && first[1] === last[1]) {
                      hClean.pop();
                    }
                  }
                  if (hClean.length >= 3) cleanedHoles.push(hClean);
                });

                let contour2D = outerRing.map((pt) => new THREE.Vector2(pt[0], pt[1]));
                if (THREE.ShapeUtils.isClockWise(contour2D)) {
                  outerRing.reverse();
                  contour2D = outerRing.map((pt) => new THREE.Vector2(pt[0], pt[1]));
                }

                const holes2D: THREE.Vector2[][] = [];
                const processedHoles: Coordinate2D[][] = [];
                cleanedHoles.forEach((h) => {
                  let hCoords = [...h];
                  let h2d = hCoords.map((pt) => new THREE.Vector2(pt[0], pt[1]));
                  if (!THREE.ShapeUtils.isClockWise(h2d)) {
                    hCoords.reverse();
                    h2d = hCoords.map((pt) => new THREE.Vector2(pt[0], pt[1]));
                  }
                  holes2D.push(h2d);
                  processedHoles.push(hCoords);
                });

                const triangleIndices = THREE.ShapeUtils.triangulateShape(contour2D, holes2D);
                const allVertexPoints: Coordinate2D[] = [...outerRing];
                processedHoles.forEach((h) => allVertexPoints.push(...h));

                const positions: number[] = [];
                allVertexPoints.forEach(([lng, lat]) => {
                  const p = latLngToPlanar(lng, lat, PLANAR_SCALE, 0);
                  positions.push(p.x, p.y, p.z);
                });

                const indices: number[] = [];
                triangleIndices.forEach((tri) => {
                  indices.push(tri[0], tri[1], tri[2]);
                });

                if (indices.length > 0) {
                  const fillGeom = new THREE.BufferGeometry();
                  fillGeom.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
                  fillGeom.setIndex(indices);
                  fillGeom.computeVertexNormals();
                  indiaGroup.add(new THREE.Mesh(fillGeom, fillMaterial));
                }

                // Crisp cyan state boundary line
                const closedPts = [...outerRing, outerRing[0]].map(([lng, lat]) =>
                  latLngToPlanar(lng, lat, PLANAR_SCALE, 0.18),
                );
                indiaGroup.add(
                  new THREE.Line(
                    new THREE.BufferGeometry().setFromPoints(closedPts),
                    borderMaterial,
                  ),
                );
              });
            });
          }

          // Regional grid intelligence nodes
          REGIONAL_GRID_NODES.forEach((node) => {
            const pos = latLngToPlanar(node.lng, node.lat, PLANAR_SCALE, 0.55);
            const nodeObj = new THREE.Group();
            nodeObj.position.copy(pos);

            const beacon = new THREE.Mesh(
              new THREE.OctahedronGeometry(0.95),
              new THREE.MeshStandardMaterial({
                color: 0x38bdf8,
                emissive: 0x38bdf8,
                emissiveIntensity: 1.0,
                metalness: 0.75,
              }),
            );
            beacon.position.z = 0.55;
            nodeObj.add(beacon);

            const ring = new THREE.Mesh(
              new THREE.RingGeometry(1.15, 1.65, 28),
              new THREE.MeshBasicMaterial({
                color: 0xb8ff65,
                transparent: true,
                opacity: 0.65,
                side: THREE.DoubleSide,
              }),
            );
            ring.position.z = 0.25;
            nodeObj.add(ring);
            pulsingRings.push(ring);
            indiaGroup.add(nodeObj);
          });

          // Inter-regional transmission corridors
          const nodeMap = new Map(REGIONAL_GRID_NODES.map((n) => [n.id, n]));
          TRANSMISSION_CORRIDORS.slice(0, 8).forEach((corr, idx) => {
            const from = nodeMap.get(corr.fromNodeId);
            const to = nodeMap.get(corr.toNodeId);
            if (!from || !to) return;

            const p1 = latLngToPlanar(from.lng, from.lat, PLANAR_SCALE, 0.75);
            const p2 = latLngToPlanar(to.lng, to.lat, PLANAR_SCALE, 0.75);
            const curve = createPlanarCorridorCurve(p1, p2, 3.6);

            indiaGroup.add(
              new THREE.Line(
                new THREE.BufferGeometry().setFromPoints(curve.getPoints(32)),
                new THREE.LineBasicMaterial({
                  color: corr.voltageKV === 800 ? 0xb8ff65 : 0x38bdf8,
                  transparent: true,
                  opacity: 0.55,
                }),
              ),
            );

            const particle = new THREE.Mesh(
              new THREE.SphereGeometry(0.42, 8, 8),
              new THREE.MeshBasicMaterial({
                color: corr.voltageKV === 800 ? 0xb8ff65 : 0x38bdf8,
              }),
            );
            indiaGroup.add(particle);
            flowParticles.push({
              curve,
              mesh: particle,
              speed: 0.22 + (idx % 3) * 0.05,
              offset: (idx * 0.22) % 1,
            });
          });

          setLoading(false);
        })
        .catch(() => setLoading(false));

      const resizeObs = new ResizeObserver((entries) => {
        for (const e of entries) {
          const { width: w, height: h } = e.contentRect;
          if (w > 0 && h > 0) {
            camera.aspect = w / h;
            camera.updateProjectionMatrix();
            renderer.setSize(w, h);
          }
        }
      });
      resizeObs.observe(container);

      const startTime = performance.now();
      const animate = () => {
        animFrameIdRef.current = requestAnimationFrame(animate);
        const now = performance.now();
        const elapsed = (now - startTime) / 1000;

        const approach = approachRef.current;
        if (approach?.active) {
          const progress = Math.min((now - approach.startTime) / approach.duration, 1);
          const t = easeInOutCubic(progress);

          camera.position.lerpVectors(approach.startCamPos, approach.targetCamPos, t);
          controls.target.set(0, 0, 0);
          indiaGroup.rotation.x = approach.startRotX * (1 - t);
          indiaGroup.rotation.y = approach.startRotY * (1 - t);

          const pulseIntensity = Math.sin(progress * Math.PI);
          approachLight.intensity = pulseIntensity * 3.2;

          if (progress >= 0.65) {
            const iriProgress = easeInCubic((progress - 0.65) / 0.35);
            setOverlayDOM(iriProgress);
          }

          if (progress >= 1) {
            approach.active = false;
            setTimeout(() => {
              onEnterCompleteRef.current?.();
              approach.onComplete();
            }, 80);
          }
        } else {
          controls.update();
          approachLight.intensity = 0;

          if (!prefersReducedMotion && !userInteracting) {
            indiaGroup.rotation.y = Math.sin(elapsed * 0.35) * 0.08;
            indiaGroup.rotation.x = Math.cos(elapsed * 0.25) * 0.03;
          }
        }

        if (!prefersReducedMotion) {
          const s = 1.0 + 0.22 * Math.sin(elapsed * 2.4);
          pulsingRings.forEach((r) => r.scale.set(s, s, 1));
          flowParticles.forEach((fp) => {
            const pt = (elapsed * fp.speed + fp.offset) % 1;
            fp.mesh.position.copy(fp.curve.getPoint(pt));
          });
        }

        renderer.render(scene, camera);
      };
      animate();

      return () => {
        if (animFrameIdRef.current) cancelAnimationFrame(animFrameIdRef.current);
        approachRef.current = null;
        controls.removeEventListener('start', onControlStart);
        controls.removeEventListener('end', onControlEnd);
        controls.dispose();
        resizeObs.disconnect();
        renderer.dispose();
        scene.traverse((obj) => {
          if (obj instanceof THREE.Mesh || obj instanceof THREE.Line) {
            obj.geometry?.dispose();
            if (Array.isArray(obj.material)) obj.material.forEach((m) => m.dispose());
            else obj.material?.dispose();
          }
        });
      };
    }, [prefersReducedMotion, setOverlayDOM]);

    if (webGLError) {
      return (
        <div className="relative w-full h-full flex items-center justify-center p-8 bg-[#050B14]">
          <div className="flex flex-col items-center text-center p-8 rounded-2xl bg-[#071324] border border-[#162C4A] shadow-2xl max-w-md">
            <div className="w-20 h-20 rounded-full border border-[#38BDF8] flex items-center justify-center mb-4 bg-[#0A1A30]">
              <span className="font-devanagari text-2xl font-bold text-[#38BDF8]">ऊर्जा</span>
            </div>
            <h3 className="font-display font-semibold text-lg text-white mb-2">
              UrjaSetu India Edge Fabric
            </h3>
            <p className="text-xs text-slate-400 font-sans leading-relaxed">
              WebGL context is currently unavailable. The federated intelligence dashboard
              is still fully accessible — click &quot;Explore Fabric&quot; to proceed.
            </p>
          </div>
        </div>
      );
    }

    return (
      <div
        ref={containerRef}
        className="relative w-full h-full select-none"
        style={{ minHeight: '420px' }}
      >
        <canvas
          ref={canvasRef}
          className="w-full h-full cursor-grab active:cursor-grabbing outline-none"
        />

        <div
          ref={overlayRef}
          className="absolute inset-0 z-30 pointer-events-none"
          style={{
            display: 'none',
            opacity: 0,
            background:
              'radial-gradient(ellipse at center, rgba(4,16,32,0.98) 0%, rgba(2,8,18,1) 68%)',
          }}
        />

        {loading && (
          <div className="absolute inset-0 flex flex-col items-center justify-center bg-[#030712]/75 backdrop-blur-sm z-20">
            <div className="relative flex items-center justify-center w-12 h-12 mb-3">
              <div className="absolute w-full h-full border-2 border-[#1E3A5F] rounded-full" />
              <div className="absolute w-full h-full border-2 border-t-[#38BDF8] border-r-[#B8FF65] rounded-full animate-spin" />
              <span className="font-devanagari text-xs text-[#38BDF8]">ऊर्जा</span>
            </div>
            <span className="text-[11px] font-mono tracking-widest text-slate-400 uppercase">
              CALIBRATING INDIA GRID...
            </span>
          </div>
        )}

        <div className="absolute bottom-5 right-5 z-10">
          <button
            onClick={handleResetToIndia}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[#071324]/90 hover:bg-[#0C1D33] border border-[#182F4E] text-slate-300 hover:text-white text-xs font-mono backdrop-blur-md transition-all shadow-lg focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-[#38BDF8]"
            title="Reset camera to default India view"
            aria-label="Reset camera to default India view"
          >
            <RotateCcw className="w-3.5 h-3.5 text-[#38BDF8]" />
            <span>RESET VIEW</span>
          </button>
        </div>

        <div className="absolute bottom-5 left-5 z-10 hidden sm:flex items-center gap-2 text-[10px] font-mono text-slate-500 bg-[#050D18]/85 px-3 py-1.5 rounded-lg border border-[#0F1E2E] backdrop-blur-sm pointer-events-none">
          <span className="w-1.5 h-1.5 rounded-full bg-[#38BDF8] animate-pulse" />
          <span>ANCHOR: 82.5°E 22.0°N — INDIA GRID</span>
        </div>
      </div>
    );
  }
);

CinematicEarth.displayName = 'CinematicEarth';
