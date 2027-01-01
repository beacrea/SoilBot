#pragma once
// Zone registry + 20x4 LCD renderer. Each zone package publishes a snapshot here;
// the physical LCD (ESP32) and the LCD mirror text sensors (host sim) both render
// from it, so they can never disagree. Pure C++17: covered by tests/native.

#include <cmath>
#include <cstdio>
#include <cstring>

#include "plants.h"
#include "soilbot/bands.h"

namespace soilbot {

constexpr int LCD_COLS = 20;
constexpr int LCD_ROWS = 4;
constexpr int MAX_ZONES = 8;

// CGRAM slots (ESPHome user_characters positions). Slot 0 is unusable from a
// C string (it's the terminator), which is exactly what bit v1's createChar(8).
enum Glyph : char { G_DROP = 1, G_FLOWER = 2, G_GLASS = 3, G_BONE = 4, G_HEART = 5, G_SUN = 6 };

inline const PlantProfile &plant_or_default(uint32_t hash) {
  if (const PlantProfile *p = find_by_hash(PLANTS, PLANT_COUNT, hash)) return *p;
  if (const PlantProfile *p = find_by_hash(PLANTS, PLANT_COUNT, plant_hash(DEFAULT_PLANT_ID))) return *p;
  return PLANTS[0];
}

struct ZoneSnapshot {
  bool used = false;
  char label[8] = {0};  // "z1"
  const PlantProfile *plant = nullptr;
  float pct = NAN;
  float mv = NAN;
  Band band = Band::UNKNOWN;
};

class Registry {
 public:
  void publish(int index, const char *label, const PlantProfile &plant, float mv, float pct) {
    if (index < 0 || index >= MAX_ZONES) return;
    ZoneSnapshot &z = zones_[index];
    z.used = true;
    std::snprintf(z.label, sizeof(z.label), "%s", label);
    z.plant = &plant;
    z.mv = mv;
    z.pct = pct;
    z.band = classify(pct, plant);
  }
  int count() const {
    int n = 0;
    for (const auto &z : zones_) n += z.used;
    return n;
  }
  // Page k -> k-th used zone (zones may be sparse by index).
  const ZoneSnapshot *page_zone(int page, int *ordinal = nullptr) const {
    const int n = count();
    if (n == 0) return nullptr;
    int want = ((page % n) + n) % n, seen = 0;
    for (const auto &z : zones_) {
      if (!z.used) continue;
      if (seen == want) {
        if (ordinal) *ordinal = seen;
        return &z;
      }
      ++seen;
    }
    return nullptr;
  }
  void next_page() { ++page_; }
  int page() const { return page_; }
  void reset() { *this = Registry(); }

 private:
  ZoneSnapshot zones_[MAX_ZONES];
  int page_ = 0;
};

inline Registry &registry() {
  static Registry r;
  return r;
}

inline char band_glyph(Band b) {
  switch (b) {
    case Band::TOO_WET: return G_DROP;
    case Band::GREAT: return G_FLOWER;
    case Band::NEED_WATER: return G_GLASS;
    case Band::DRY: return G_BONE;
    default: return '?';
  }
}

// ASCII stand-ins for glyphs in the browser/log mirror. Plant names can't contain
// these (schema restricts name chars), so the mirror is unambiguous.
inline char glyph_ascii(char c) {
  switch (c) {
    case G_DROP: return '~';
    case G_FLOWER: return '*';
    case G_GLASS: return '^';
    case G_BONE: return '#';
    case G_HEART: return '@';
    case G_SUN: return '$';
    default: return c;
  }
}

// Left-aligned text padded with `fill` to exactly 20 cols (+NUL).
inline void put_row(char *row, const char *text, char fill = ' ') {
  int n = 0;
  for (; text[n] && n < LCD_COLS; n++) row[n] = text[n];
  for (; n < LCD_COLS; n++) row[n] = fill;
  row[LCD_COLS] = '\0';
}

// Render one page into rows[4][21]. ascii=true swaps glyphs for printable chars.
inline void render_lcd(const Registry &reg, char rows[LCD_ROWS][LCD_COLS + 1], bool ascii = false) {
  char buf[LCD_COLS * 2];
  int ordinal = 0;
  const ZoneSnapshot *z = reg.page_zone(reg.page(), &ordinal);
  if (!z) {  // boot screen, from the v1 sketch
    char sun[LCD_COLS + 1], flowers[LCD_COLS + 1];
    put_row(sun, "", G_SUN);
    put_row(flowers, "", G_FLOWER);
    std::memcpy(rows[0], sun, sizeof(sun));
    std::snprintf(buf, sizeof(buf), "SoilBot is online %c!", G_HEART);
    put_row(rows[1], buf);
    put_row(rows[2], "-.-.-.-.-.-.-.-.-.-.");
    std::memcpy(rows[3], flowers, sizeof(flowers));
  } else {
    std::snprintf(buf, sizeof(buf), "-- %.16s (%s) ", z->plant ? z->plant->name : "?", z->label);
    put_row(rows[0], buf, '-');
    if (std::isnan(z->pct)) std::snprintf(buf, sizeof(buf), "Moisture: --");
    else std::snprintf(buf, sizeof(buf), "Moisture: %d%%", static_cast<int>(std::lround(z->pct)));
    put_row(rows[1], buf);
    const char g = band_glyph(z->band);
    std::snprintf(buf, sizeof(buf), "%c%c%c %s", g, g, g, band_text(z->band));
    put_row(rows[2], buf);
    char mv[12];
    if (std::isnan(z->mv)) std::snprintf(mv, sizeof(mv), "-- mV");
    else std::snprintf(mv, sizeof(mv), "%d mV", static_cast<int>(std::lround(z->mv)));
    std::snprintf(buf, sizeof(buf), "zone %d/%d", ordinal + 1, reg.count());
    const int pad = LCD_COLS - static_cast<int>(std::strlen(buf)) - static_cast<int>(std::strlen(mv));
    std::snprintf(buf + std::strlen(buf), sizeof(buf) - std::strlen(buf), "%*s%s", pad > 0 ? pad : 1, "", mv);
    put_row(rows[3], buf);
  }
  if (ascii)
    for (int r = 0; r < LCD_ROWS; r++)
      for (int c = 0; c < LCD_COLS; c++) rows[r][c] = glyph_ascii(rows[r][c]);
}

}  // namespace soilbot
