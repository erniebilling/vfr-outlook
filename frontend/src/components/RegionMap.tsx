import { useMemo } from 'react'
import type { AirportForecast } from '../types/forecast'
import AirportMap from './AirportMap'

interface Props {
  airports: AirportForecast[]
  centerLat: number
  centerLon: number
  radiusMiles: number
  dayIndex: number
  selectedIcao: string | null
  onSelect: (icao: string) => void
}

export default function RegionMap({ airports, centerLat, centerLon, radiusMiles, dayIndex, selectedIcao, onSelect }: Props) {
  const fitBounds = useMemo(() => {
    if (airports.length === 0) {
      const degPad = radiusMiles / 69
      return [
        { lat: centerLat - degPad, lon: centerLon - degPad },
        { lat: centerLat + degPad, lon: centerLon + degPad },
      ] as [{ lat: number; lon: number }, { lat: number; lon: number }]
    }
    const lats = airports.map(a => a.lat)
    const lons = airports.map(a => a.lon)
    const minLat = Math.min(...lats)
    const maxLat = Math.max(...lats)
    const minLon = Math.min(...lons)
    const maxLon = Math.max(...lons)
    // Add 15% padding around the actual airport spread
    const latPad = Math.max((maxLat - minLat) * 0.15, 0.1)
    const lonPad = Math.max((maxLon - minLon) * 0.15, 0.1)
    return [
      { lat: minLat - latPad, lon: minLon - lonPad },
      { lat: maxLat + latPad, lon: maxLon + lonPad },
    ] as [{ lat: number; lon: number }, { lat: number; lon: number }]
  }, [airports, centerLat, centerLon, radiusMiles])

  return (
    <AirportMap
      airports={airports}
      dayIndex={dayIndex}
      fitBounds={fitBounds}
      selectedIcao={selectedIcao}
      onSelect={onSelect}
    />
  )
}
