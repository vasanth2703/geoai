import { useEffect, useMemo, useRef, useState } from 'react'
import maplibregl from 'maplibre-gl'
import * as turf from '@turf/turf'
import {
  TerraDraw,
  TerraDrawPointMode,
  TerraDrawPolygonMode,
  TerraDrawRenderMode,
  TerraDrawSelectMode,
} from 'terra-draw'
import { TerraDrawMapLibreGLAdapter } from 'terra-draw-maplibre-gl-adapter'
import {
  GitCompare,
  Globe,
  Map as MapIcon,
  MapPin,
  Minus,
  MousePointer,
  Pentagon,
  Plus,
  RotateCcw,
  Search,
  Trash2,
} from 'lucide-react'
import type { ChennaiPreset, GeoJSONGeometry, GeometrySelection, MapOverlayLayer, SelectionMode } from '../types/geoai'

interface MapWorkspaceProps {
  selection: GeometrySelection | null
  onSelectionChange: (sel: GeometrySelection | null) => void
  comparisonSelection: GeometrySelection | null
  onComparisonChange: (sel: GeometrySelection | null) => void
  overlays: MapOverlayLayer[]
  presets: ChennaiPreset[]
  regionScopeFootnote?: string
  focusNonce?: number
}

type DrawTool = 'select' | 'point' | 'polygon'

const BASEMAP_STYLE: maplibregl.StyleSpecification = {
  version: 8,
  sources: {
    osm: {
      type: 'raster',
      tiles: ['https://tile.openstreetmap.org/{z}/{x}/{y}.png'],
      tileSize: 256,
      attribution: '© OpenStreetMap contributors',
    },
    esri: {
      type: 'raster',
      tiles: ['https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}'],
      tileSize: 256,
      attribution: 'Esri, Maxar, Earthstar Geographics (Visual Reference Basemap)',
    },
  },
  layers: [
    { id: 'osm-tiles', type: 'raster', source: 'osm', layout: { visibility: 'visible' } },
    { id: 'esri-sat', type: 'raster', source: 'esri', layout: { visibility: 'none' } },
  ],
}

export function utmEpsgLabel(lon: number, lat: number): string {
  const zone = Math.floor((lon + 180) / 6) + 1
  const epsg = (lat >= 0 ? 32600 : 32700) + zone
  return `EPSG:${epsg} (UTM ${zone}${lat >= 0 ? 'N' : 'S'})`
}

export function MapWorkspace({
  selection,
  onSelectionChange,
  comparisonSelection,
  onComparisonChange,
  overlays,
  presets,
  regionScopeFootnote,
  focusNonce = 0,
}: MapWorkspaceProps) {
  const containerRef = useRef<HTMLDivElement | null>(null)
  const mapRef = useRef<maplibregl.Map | null>(null)
  const drawRef = useRef<TerraDraw | null>(null)
  const clickableLayerIdsRef = useRef<string[]>([])

  const [mapReady, setMapReady] = useState(false)
  const [basemap, setBasemap] = useState<'street' | 'satellite'>('street')
  const [selectedRegionId, setSelectedRegionId] = useState<string>('')
  const [activeTool, setActiveTool] = useState<DrawTool>('polygon')
  const [pointRadiusM, setPointRadiusM] = useState<number>(1000)
  const [searchQuery, setSearchQuery] = useState('')
  const [searchError, setSearchError] = useState<string | null>(null)
  const [searching, setSearching] = useState(false)
  const [compareMode, setCompareMode] = useState(false)

  const syncSnapshotToParent = (draw: TerraDraw, radiusM: number, isCompare: boolean) => {
    const snap = draw.getSnapshot()
    if (!snap || snap.length === 0) {
      if (!isCompare) onSelectionChange(null)
      return
    }
    const last = snap[snap.length - 1]
    const geom = last.geometry as unknown as GeoJSONGeometry
    let mode: SelectionMode = 'polygon'
    if (geom.type === 'Point') mode = 'point'

    const nextSel: GeometrySelection = {
      geometry: geom,
      radius_m: radiusM,
      selection_mode: mode,
    }
    if (isCompare) {
      onComparisonChange(nextSel)
    } else {
      onSelectionChange(nextSel)
    }
  }

  const compareModeRef = useRef(compareMode)
  const pointRadiusRef = useRef(pointRadiusM)

  useEffect(() => {
    compareModeRef.current = compareMode
  }, [compareMode])

  useEffect(() => {
    pointRadiusRef.current = pointRadiusM
  }, [pointRadiusM])

  // Clear Terra Draw canvas if parent detaches selection
  useEffect(() => {
    if (selection === null && drawRef.current) {
      const snap = drawRef.current.getSnapshot()
      if (snap.length > 0 && !compareMode) {
        drawRef.current.clear()
      }
    }
  }, [selection, compareMode])

  useEffect(() => {
    if (!containerRef.current || mapRef.current) return

    const map = new maplibregl.Map({
      container: containerRef.current,
      style: BASEMAP_STYLE,
      center: [80.2025, 12.9225],
      zoom: 12.6,
    })
    mapRef.current = map

    map.on('load', () => {
      const adapter = new TerraDrawMapLibreGLAdapter({ map })
      const draw = new TerraDraw({
        adapter,
        modes: [
          new TerraDrawPointMode(),
          new TerraDrawPolygonMode({
            pointerDistance: 35,
            showCoordinatePoints: true,
            keyEvents: { cancel: 'Escape', finish: 'Enter' },
            styles: {
              fillColor: '#14b8a6',
              fillOpacity: 0.14,
              outlineColor: '#0f766e',
              outlineWidth: 2.5,
              closingPointWidth: 9,
              closingPointColor: '#f59e0b',
              closingPointOutlineColor: '#ffffff',
              closingPointOutlineWidth: 2,
              coordinatePointWidth: 5,
              coordinatePointColor: '#0f766e',
              coordinatePointOutlineColor: '#ffffff',
              coordinatePointOutlineWidth: 1.5,
            },
          }),
          new TerraDrawRenderMode({ modeName: 'render', styles: {} }),
          new TerraDrawSelectMode({
            flags: {
              point: { feature: { draggable: true } },
              polygon: { feature: { draggable: true, coordinates: { midpoints: true, draggable: true, deletable: true } } },
            },
          }),
        ],
      })
      draw.start()
      draw.setMode('polygon')
      drawRef.current = draw

      draw.on('finish', () => {
        syncSnapshotToParent(draw, pointRadiusRef.current, compareModeRef.current)
      })
      draw.on('change', (_ids, type) => {
        if (type === 'update' || type === 'delete') {
          syncSnapshotToParent(draw, pointRadiusRef.current, compareModeRef.current)
        }
      })

      map.on('click', (e) => {
        const ids = clickableLayerIdsRef.current.filter((id) => Boolean(map.getLayer(id)))
        if (!ids.length) return
        const feats = map.queryRenderedFeatures(e.point, { layers: ids })
        if (!feats.length) return
        const props = feats[0].properties || {}
        const rows = Object.entries(props)
          .slice(0, 6)
          .map(([k, v]) => `<div><b>${k}:</b> ${String(v)}</div>`)
          .join('')
        new maplibregl.Popup({ closeButton: true, maxWidth: '260px' })
          .setLngLat(e.lngLat)
          .setHTML(`<div style="font-size:11px;line-height:1.4">${rows}</div>`)
          .addTo(map)
      })

      setMapReady(true)
    })

    return () => {
      drawRef.current?.stop()
      map.remove()
      mapRef.current = null
      drawRef.current = null
    }
  }, [])

  const handleToolSelect = (tool: DrawTool) => {
    setActiveTool(tool)
    if (drawRef.current) {
      drawRef.current.setMode(tool)
    }
  }

  const handleToggleBasemap = () => {
    const next = basemap === 'street' ? 'satellite' : 'street'
    setBasemap(next)
    const map = mapRef.current
    if (map && map.isStyleLoaded()) {
      if (map.getLayer('osm-tiles')) {
        map.setLayoutProperty('osm-tiles', 'visibility', next === 'street' ? 'visible' : 'none')
      }
      if (map.getLayer('esri-sat')) {
        map.setLayoutProperty('esri-sat', 'visibility', next === 'satellite' ? 'visible' : 'none')
      }
    }
  }

  useEffect(() => {
    if (selection && selection.selection_mode === 'point' && selection.radius_m !== pointRadiusM) {
      onSelectionChange({ ...selection, radius_m: pointRadiusM })
    }
  }, [pointRadiusM])

  // Render analytical raster_image + GeoJSON vector overlays & click popups
  useEffect(() => {
    const map = mapRef.current
    if (!map || !mapReady) return

    const renderAllLayers = () => {
      const existingStyle = map.getStyle()
      if (existingStyle?.layers) {
        for (const l of existingStyle.layers) {
          if (l.id.startsWith('geoai-layer-') && map.getLayer(l.id)) {
            map.removeLayer(l.id)
          }
        }
      }
      if (existingStyle?.sources) {
        for (const s of Object.keys(existingStyle.sources)) {
          if (s.startsWith('geoai-src-') && map.getSource(s)) {
            map.removeSource(s)
          }
        }
      }

      if (selection?.geometry.type === 'Point') {
        const coords = selection.geometry.coordinates as [number, number]
        const circlePoly = turf.circle(coords, selection.radius_m / 1000, { steps: 64, units: 'kilometers' })
        map.addSource('geoai-src-point-buffer', { type: 'geojson', data: circlePoly })
        map.addLayer({
          id: 'geoai-layer-point-buffer-fill',
          type: 'fill',
          source: 'geoai-src-point-buffer',
          paint: { 'fill-color': '#0f766e', 'fill-opacity': 0.1 },
        })
        map.addLayer({
          id: 'geoai-layer-point-buffer-line',
          type: 'line',
          source: 'geoai-src-point-buffer',
          paint: { 'line-color': '#0f766e', 'line-width': 2, 'line-dasharray': [2, 2] },
        })
        map.addSource('geoai-src-active-aoi', {
          type: 'geojson',
          data: { type: 'Feature', properties: {}, geometry: selection.geometry as never },
        })
        map.addLayer({
          id: 'geoai-layer-active-aoi-pt',
          type: 'circle',
          source: 'geoai-src-active-aoi',
          paint: { 'circle-radius': 6, 'circle-color': '#0f766e', 'circle-stroke-color': '#ffffff', 'circle-stroke-width': 2 },
        })
      } else if (selection) {
        map.addSource('geoai-src-active-aoi', {
          type: 'geojson',
          data: { type: 'Feature', properties: {}, geometry: selection.geometry as never },
        })
        map.addLayer({
          id: 'geoai-layer-active-aoi-fill',
          type: 'fill',
          source: 'geoai-src-active-aoi',
          paint: { 'fill-color': '#14b8a6', 'fill-opacity': 0.08 },
        })
        map.addLayer({
          id: 'geoai-layer-active-aoi-line',
          type: 'line',
          source: 'geoai-src-active-aoi',
          paint: { 'line-color': '#0f766e', 'line-width': 2.5 },
        })
      }

      if (comparisonSelection) {
        map.addSource('geoai-src-compare', {
          type: 'geojson',
          data: { type: 'Feature', properties: {}, geometry: comparisonSelection.geometry as never },
        })
        map.addLayer({
          id: 'geoai-layer-compare-line',
          type: 'line',
          source: 'geoai-src-compare',
          paint: { 'line-color': '#7c3aed', 'line-width': 2.5 },
        })
      }

      // Place GeoAI overlays beneath Terra Draw active selection layers so user-drawn outlines stay visible
      const beforeDrawId = existingStyle?.layers?.find((l) => l.id.startsWith('td-'))?.id

      // 1. Render Sentinel / DEM raster image layers first (underneath vector overlays)
      for (const layer of overlays) {
        if (!layer.visible || layer.category !== 'raster_image' || !layer.image_data_url || !layer.image_bounds) continue
        const srcId = `geoai-src-${layer.id}`
        map.addSource(srcId, {
          type: 'image',
          url: layer.image_data_url,
          coordinates: layer.image_bounds as [[number, number], [number, number], [number, number], [number, number]],
        })
        map.addLayer(
          {
            id: `geoai-layer-${layer.id}-raster`,
            type: 'raster',
            source: srcId,
            paint: { 'raster-opacity': 0.78, 'raster-resampling': 'linear' },
          },
          beforeDrawId,
        )
      }

      // 2. Render GeoJSON vector & derived polygon layers on top
      const clickableLayerIds: string[] = []
      for (const layer of overlays) {
        if (!layer.visible || layer.category === 'raster_image' || !layer.geojson.features.length) continue
        const srcId = `geoai-src-${layer.id}`
        map.addSource(srcId, { type: 'geojson', data: layer.geojson as never })

        const sampleType = layer.geojson.features[0]?.geometry?.type
        if (sampleType === 'Point') {
          const lid = `geoai-layer-${layer.id}-pts`
          map.addLayer({
            id: lid,
            type: 'circle',
            source: srcId,
            paint: {
              'circle-radius': 6,
              'circle-color': layer.color,
              'circle-stroke-color': '#ffffff',
              'circle-stroke-width': 1.5,
            },
          })
          clickableLayerIds.push(lid)
        } else if (sampleType === 'LineString' || sampleType === 'MultiLineString') {
          const lid = `geoai-layer-${layer.id}-lines`
          map.addLayer({
            id: lid,
            type: 'line',
            source: srcId,
            paint: { 'line-color': layer.color, 'line-width': 2.2, 'line-opacity': 0.85 },
          })
          clickableLayerIds.push(lid)
        } else {
          const fillId = `geoai-layer-${layer.id}-fill`
          map.addLayer({
            id: fillId,
            type: 'fill',
            source: srcId,
            paint: { 'fill-color': layer.color, 'fill-opacity': 0.35 },
          })
          map.addLayer({
            id: `geoai-layer-${layer.id}-outline`,
            type: 'line',
            source: srcId,
            paint: { 'line-color': layer.color, 'line-width': 1.5 },
          })
          clickableLayerIds.push(fillId)
        }
      }

      clickableLayerIdsRef.current = clickableLayerIds
    }

    if (map.isStyleLoaded()) {
      renderAllLayers()
    } else {
      map.once('styledata', renderAllLayers)
    }
  }, [mapReady, overlays, selection, comparisonSelection])

  // Fly / fitBounds to restored analysis selection or overlays when clicking a past analysis
  useEffect(() => {
    const map = mapRef.current
    if (!map || !mapReady || !focusNonce) return

    drawRef.current?.clear()
    try {
      if (selection?.geometry.type === 'Point') {
        const [lon, lat] = selection.geometry.coordinates as [number, number]
        map.flyTo({ center: [lon, lat], zoom: 13.5, duration: 850 })
        return
      }
      if (selection) {
        const bbox = turf.bbox({ type: 'Feature', properties: {}, geometry: selection.geometry } as never) as [number, number, number, number]
        map.fitBounds([[bbox[0], bbox[1]], [bbox[2], bbox[3]]], { padding: 70, maxZoom: 15, duration: 850 })
        return
      }
      for (const layer of overlays) {
        if (layer.image_bounds && layer.image_bounds.length >= 4) {
          const xs = layer.image_bounds.map((c) => c[0])
          const ys = layer.image_bounds.map((c) => c[1])
          map.fitBounds([[Math.min(...xs), Math.min(...ys)], [Math.max(...xs), Math.max(...ys)]], { padding: 70, maxZoom: 15, duration: 850 })
          return
        }
        if (layer.geojson.features.length > 0) {
          const bbox = turf.bbox(layer.geojson as never) as [number, number, number, number]
          map.fitBounds([[bbox[0], bbox[1]], [bbox[2], bbox[3]]], { padding: 70, maxZoom: 15, duration: 850 })
          return
        }
      }
    } catch {
      // Ignore malformed bounds
    }
  }, [focusNonce, mapReady])

  const selectionStats = useMemo(() => {
    if (!selection) return null
    try {
      if (selection.geometry.type === 'Point') {
        const [lon, lat] = selection.geometry.coordinates as [number, number]
        const areaKm2 = (Math.PI * selection.radius_m * selection.radius_m) / 1_000_000
        return {
          modeLabel: `Point (${selection.radius_m} m radius)`,
          coordsText: `${lat.toFixed(5)}° N, ${lon.toFixed(5)}° E`,
          areaText: `${areaKm2.toFixed(2)} km² (${(areaKm2 * 100).toFixed(1)} ha)`,
          perimText: `${((2 * Math.PI * selection.radius_m) / 1000).toFixed(2)} km`,
          crsLabel: `EPSG:4326 → ${utmEpsgLabel(lon, lat)}`,
        }
      }
      const feat = { type: 'Feature', properties: {}, geometry: selection.geometry } as never
      const areaM2 = turf.area(feat)
      const perimKm = turf.length(turf.polygonToLine(feat) as never, { units: 'kilometers' })
      const center = turf.centroid(feat).geometry.coordinates
      return {
        modeLabel: selection.selection_mode === 'circle' ? 'Circle' : 'Polygon',
        coordsText: `${center[1].toFixed(5)}° N, ${center[0].toFixed(5)}° E`,
        areaText: `${(areaM2 / 1_000_000).toFixed(3)} km² (${(areaM2 / 10_000).toFixed(1)} ha)`,
        perimText: `${perimKm.toFixed(2)} km`,
        crsLabel: `EPSG:4326 → ${utmEpsgLabel(center[0], center[1])}`,
      }
    } catch {
      return null
    }
  }, [selection])

  const handleSearch = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!searchQuery.trim()) return
    setSearching(true)
    setSearchError(null)
    try {
      const resp = await fetch(
        `https://nominatim.openstreetmap.org/search?format=json&limit=1&q=${encodeURIComponent(searchQuery)}`,
      )
      const data = (await resp.json()) as Array<{ lon: string; lat: string; display_name: string }>
      if (!data.length) {
        setSearchError('Location not found.')
        return
      }
      const lon = parseFloat(data[0].lon)
      const lat = parseFloat(data[0].lat)
      mapRef.current?.flyTo({ center: [lon, lat], zoom: 14 })
    } catch {
      setSearchError('Geocoding service unreachable.')
    } finally {
      setSearching(false)
    }
  }

  const handleApplyPreset = (preset: ChennaiPreset) => {
    setSelectedRegionId(preset.id)
    mapRef.current?.flyTo({ center: preset.center, zoom: preset.zoom })
    if (drawRef.current) {
      drawRef.current.clear()
      const id = drawRef.current.getFeatureId()
      drawRef.current.addFeatures([
        {
          id,
          type: 'Feature',
          properties: { mode: 'polygon' },
          geometry: preset.sample_polygon as never,
        },
      ])
    }
    onSelectionChange({
      geometry: preset.sample_polygon,
      radius_m: pointRadiusM,
      selection_mode: 'polygon',
      label: preset.name,
    })
  }

  const handleClear = () => {
    drawRef.current?.clear()
    onSelectionChange(null)
    onComparisonChange(null)
  }

  const handleResetView = () => {
    mapRef.current?.flyTo({ center: [80.2025, 12.9225], zoom: 12.6 })
  }

  return (
    <div className="relative h-full w-full flex-1 bg-slate-100">
      <div ref={containerRef} className="h-full w-full" />

      {/* Non-overlapping Top Overlay Stack: Region Dropdown + Search + Footnote + Left/Right Toolbars */}
      <div className="pointer-events-none absolute inset-x-3 top-3 z-10 flex flex-col gap-2">
        <div className="pointer-events-auto flex flex-wrap items-center gap-2">
          {presets.length > 0 && (
            <select
              value={selectedRegionId}
              onChange={(e) => {
                const p = presets.find((x) => x.id === e.target.value)
                if (p) handleApplyPreset(p)
              }}
              aria-label="Target Indian Region Selection"
              className="max-w-sm rounded-xl border border-teal-200 bg-white/95 px-3 py-1.5 text-xs font-medium text-slate-800 shadow-sm outline-none backdrop-blur"
            >
              <option value="" disabled>
                Select Target Region ({presets.length} Curated AOIs)...
              </option>
              {presets.map((p) => {
                const isCached = Boolean(p.overture_cached || p.ms_buildings_cached || p.neon_cached)
                return (
                  <option key={p.id} value={p.id}>
                    {p.name}{isCached ? ' • Cached' : ''}
                  </option>
                )
              })}
            </select>
          )}

          <form
            onSubmit={handleSearch}
            className="flex w-64 items-center rounded-xl border border-slate-200 bg-white/95 px-3 py-1.5 shadow-sm backdrop-blur"
          >
            <Search className="mr-2 h-4 w-4 text-slate-400" />
            <input
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Jump map (auto-caches footprints)..."
              className="w-full bg-transparent text-xs text-slate-800 outline-none placeholder:text-slate-400"
            />
            <button
              type="submit"
              disabled={searching}
              className="ml-1 rounded-md bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-700 hover:bg-slate-200"
            >
              {searching ? '...' : 'Go'}
            </button>
          </form>

          {activeTool === 'polygon' && !selection && (
            <span className="rounded-xl border border-teal-200 bg-teal-50/95 px-2.5 py-1 text-[11px] font-medium text-teal-900 shadow-sm">
              Click vertices • Double-click, click amber start dot, or press Enter to close
            </span>
          )}

          {searchError && (
            <span className="rounded-lg bg-rose-50 px-2.5 py-1 text-xs text-rose-700 shadow-sm">
              {searchError}
            </span>
          )}
        </div>

        {regionScopeFootnote && (
          <p className="pointer-events-auto w-fit max-w-4xl rounded-lg border border-slate-200/80 bg-white/90 px-2.5 py-1 text-[10px] leading-snug text-slate-600 shadow-sm backdrop-blur">
            <span className="font-semibold text-teal-800">Scope Note:</span> {regionScopeFootnote}
          </p>
        )}

        {/* Toolbars flow cleanly below top search + footnote so text is never covered */}
        <div className="flex items-start justify-between pt-0.5">
          <div className="pointer-events-auto flex flex-col gap-2">
            <div className="flex flex-col gap-1.5 rounded-xl border border-slate-200 bg-white/95 p-1.5 shadow-sm backdrop-blur">
              {[
                { id: 'polygon' as DrawTool, label: 'Draw Polygon', icon: Pentagon },
                { id: 'point' as DrawTool, label: 'Select Point', icon: MapPin },
                { id: 'select' as DrawTool, label: 'Edit Geometry', icon: MousePointer },
              ].map(({ id, label, icon: Icon }) => (
                <button
                  key={id}
                  onClick={() => handleToolSelect(id)}
                  title={label}
                  className={`flex items-center gap-2 rounded-lg px-2.5 py-1.5 text-xs font-medium transition ${
                    activeTool === id
                      ? 'bg-teal-700 text-white shadow-sm'
                      : 'text-slate-700 hover:bg-slate-100'
                  }`}
                >
                  <Icon className="h-3.5 w-3.5" />
                  <span className="hidden xl:inline">{label}</span>
                </button>
              ))}

              <div className="my-0.5 border-t border-slate-200" />

              <button
                onClick={() => setCompareMode((v) => !v)}
                title="Select a second region to compare"
                className={`flex items-center gap-2 rounded-lg px-2.5 py-1.5 text-xs font-medium transition ${
                  compareMode ? 'bg-violet-600 text-white' : 'text-slate-700 hover:bg-slate-100'
                }`}
              >
                <GitCompare className="h-3.5 w-3.5" />
                <span className="hidden xl:inline">{compareMode ? 'Setting B' : 'Compare B'}</span>
              </button>

              <button
                onClick={handleClear}
                title="Clear selection"
                className="flex items-center gap-2 rounded-lg px-2.5 py-1.5 text-xs font-medium text-rose-600 hover:bg-rose-50"
              >
                <Trash2 className="h-3.5 w-3.5" />
                <span className="hidden xl:inline">Clear</span>
              </button>
            </div>

            {(activeTool === 'point' || selection?.selection_mode === 'point') && (
              <div className="w-52 rounded-xl border border-slate-200 bg-white/95 p-2.5 shadow-sm backdrop-blur">
                <div className="flex items-center justify-between text-[11px] font-medium text-slate-700">
                  <span>Point Analysis Radius</span>
                  <span className="text-teal-700">{pointRadiusM} m</span>
                </div>
                <input
                  type="range"
                  min={250}
                  max={5000}
                  step={250}
                  value={pointRadiusM}
                  onChange={(e) => setPointRadiusM(Number(e.target.value))}
                  className="mt-1.5 w-full accent-teal-700"
                />
              </div>
            )}
          </div>

          <div className="pointer-events-auto flex flex-col gap-1.5">
            <button
              onClick={handleToggleBasemap}
              title="Toggle Street (OSM) / Satellite (Esri World Imagery) — Visual UI Display Only (Never Scraped or Fed to ML)"
              className="flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white/95 px-2.5 py-2 text-xs font-medium text-slate-700 shadow-sm hover:bg-slate-50"
            >
              {basemap === 'street' ? <Globe className="h-3.5 w-3.5 text-teal-700" /> : <MapIcon className="h-3.5 w-3.5 text-teal-700" />}
              <span>{basemap === 'street' ? 'Satellite' : 'Street'}</span>
            </button>

            <div className="flex flex-col overflow-hidden rounded-xl border border-slate-200 bg-white/95 shadow-sm">
              <button
                onClick={() => mapRef.current?.zoomIn()}
                className="p-2 text-slate-700 hover:bg-slate-100"
                title="Zoom in"
              >
                <Plus className="h-3.5 w-3.5" />
              </button>
              <button
                onClick={() => mapRef.current?.zoomOut()}
                className="border-t border-slate-100 p-2 text-slate-700 hover:bg-slate-100"
                title="Zoom out"
              >
                <Minus className="h-3.5 w-3.5" />
              </button>
              <button
                onClick={handleResetView}
                className="border-t border-slate-100 p-2 text-slate-700 hover:bg-slate-100"
                title="Reset map view"
              >
                <RotateCcw className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        </div>
      </div>

      {/* Bottom-Left Selected Geometry & CRS Readout */}
      <div className="absolute bottom-3 left-3 z-10 max-w-md rounded-xl border border-slate-200 bg-white/95 px-3 py-2 text-xs shadow-sm backdrop-blur">
        {selectionStats ? (
          <div className="space-y-0.5">
            <div className="flex flex-wrap items-center gap-2 font-semibold text-slate-800">
              <span className="h-2 w-2 rounded-full bg-teal-600" />
              <span>{selectionStats.modeLabel}</span>
              <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] text-slate-700">
                {selectionStats.crsLabel}
              </span>
              {comparisonSelection && <span className="rounded bg-violet-100 px-1.5 py-0.5 text-[10px] text-violet-700">+ Region B active</span>}
            </div>
            <p className="text-[11px] text-slate-600">
              Center: {selectionStats.coordsText} • Area: <b>{selectionStats.areaText}</b> • Perim: {selectionStats.perimText}
            </p>
          </div>
        ) : (
          <p className="text-[11px] text-slate-600">
            Use <b>Draw Polygon</b>, <b>Select Point</b>, or choose a <b>Target Region</b> above.
          </p>
        )}
      </div>

      {/* Bottom-Right Map Legend */}
      {overlays.some((o) => o.visible) && (
        <div className="absolute bottom-3 right-3 z-10 max-w-xs rounded-xl border border-slate-200 bg-white/95 px-3 py-2 text-[11px] shadow-sm backdrop-blur">
          <p className="mb-1 font-semibold text-slate-700">Map Legend (Click features for info)</p>
          <div className="space-y-1">
            {overlays
              .filter((o) => o.visible)
              .map((o) => (
                <div key={o.id} className="flex items-center gap-2 text-slate-600">
                  <span className="h-2.5 w-2.5 shrink-0 rounded-sm" style={{ backgroundColor: o.color }} />
                  <span className="truncate">{o.name}</span>
                </div>
              ))}
          </div>
        </div>
      )}
    </div>
  )
}
