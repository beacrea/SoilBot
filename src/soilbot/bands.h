#pragma once
// SoilBot moisture model: millivolts -> percent (per-pot calibration) -> band (per-plant profile).
// Pure C++17, no ESPHome/Arduino deps, so tests/native can exercise it on the host.

#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstring>

namespace soilbot {

struct PlantProfile {
  const char *id;
  const char *name;
  uint8_t too_wet_above;  // pct > this: overwatered
  uint8_t happy_above;    // pct > this: doing great
  uint8_t thirsty_above;  // pct > this: needs water; <= this: dry as bones
  bool estimate;          // bands not yet tuned on real hardware
};

enum class Band : uint8_t { UNKNOWN, DRY, NEED_WATER, GREAT, TOO_WET };

// Calibration spans narrower than this are treated as "not calibrated":
// the percentage would be dominated by ADC noise.
constexpr float MIN_SPAN_MV = 100.0f;

// Map a reading onto 0-100 % between the pot's dry and wet reference readings.
// Polarity-agnostic: capacitive sensors read LOWER when wet (dry_mv > wet_mv),
// resistive ones higher; the same formula covers both. NaN when uncalibrated
// or the reading itself is NaN.
inline float to_percent(float mv, float dry_mv, float wet_mv) {
  const float span = dry_mv - wet_mv;
  if (std::isnan(mv) || std::isnan(span) || std::fabs(span) < MIN_SPAN_MV) return NAN;
  const float pct = (dry_mv - mv) / span * 100.0f;
  return pct < 0.0f ? 0.0f : (pct > 100.0f ? 100.0f : pct);
}

// Bands are decided on the whole-number % the user sees, so the LCD never shows
// "60%" next to a band that only applies above 60.
inline Band classify(float pct, const PlantProfile &p) {
  if (std::isnan(pct)) return Band::UNKNOWN;
  pct = std::round(pct);
  if (pct > p.too_wet_above) return Band::TOO_WET;
  if (pct > p.happy_above) return Band::GREAT;
  if (pct > p.thirsty_above) return Band::NEED_WATER;
  return Band::DRY;
}

// Machine-readable token for logs/tests.
inline const char *band_code(Band b) {
  switch (b) {
    case Band::DRY: return "DRY";
    case Band::NEED_WATER: return "NEED_WATER";
    case Band::GREAT: return "GREAT";
    case Band::TOO_WET: return "TOO_WET";
    default: return "UNKNOWN";
  }
}

// LCD/UI text; each fits in 16 cols after a 3-glyph + space prefix on a 20-col row.
inline const char *band_text(Band b) {
  switch (b) {
    case Band::DRY: return "Dry as bones!";
    case Band::NEED_WATER: return "Need some water";
    case Band::GREAT: return "Doing great";
    case Band::TOO_WET: return "Too much water!";
    default: return "Calibrate me";
  }
}

// Stable 32-bit id hash (FNV-1a). The selected plant is persisted as this hash
// rather than a select index, so adding/reordering library entries in a firmware
// update never silently reassigns a zone to a different plant.
constexpr uint32_t plant_hash(const char *s) {
  uint32_t h = 2166136261u;
  while (*s) h = (h ^ static_cast<uint8_t>(*s++)) * 16777619u;
  return h;
}

inline const PlantProfile *find_by_hash(const PlantProfile *plants, size_t n, uint32_t h) {
  for (size_t i = 0; i < n; i++)
    if (plant_hash(plants[i].id) == h) return &plants[i];
  return nullptr;
}

inline const PlantProfile *find_by_name(const PlantProfile *plants, size_t n, const char *name) {
  for (size_t i = 0; i < n; i++)
    if (std::strcmp(plants[i].name, name) == 0) return &plants[i];
  return nullptr;
}

}  // namespace soilbot
