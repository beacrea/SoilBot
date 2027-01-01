// Host tests for src/soilbot/bands.h + generated/plants.h.
// Build: g++ -std=c++17 -Wall -Wextra -Werror -I src -I generated tests/native/test_bands.cpp -o /tmp/test_bands
#include <cmath>
#include <cstdio>
#include <cstring>

#include "plants.h"
#include "soilbot/bands.h"

using namespace soilbot;

static int failures = 0, checks = 0;
#define CHECK(cond)                                                          \
  do {                                                                       \
    ++checks;                                                                \
    if (!(cond)) {                                                           \
      ++failures;                                                            \
      std::fprintf(stderr, "%s:%d: CHECK(%s) failed\n", __FILE__, __LINE__, #cond); \
    }                                                                        \
  } while (0)
#define CHECK_BAND(pct, plant, want) CHECK(classify((pct), (plant)) == Band::want)

static bool near(float a, float b) { return std::fabs(a - b) < 0.01f; }

static void test_to_percent_capacitive() {  // wetter = lower mV
  CHECK(near(to_percent(2700, 2700, 1300), 0));
  CHECK(near(to_percent(1300, 2700, 1300), 100));
  CHECK(near(to_percent(2000, 2700, 1300), 50));
  CHECK(near(to_percent(3300, 2700, 1300), 0));    // drier than calibrated dry: clamp
  CHECK(near(to_percent(0, 2700, 1300), 100));     // wetter than calibrated wet: clamp
}

static void test_to_percent_resistive() {  // wetter = higher mV (v1 probe)
  CHECK(near(to_percent(0, 0, 1000), 0));
  CHECK(near(to_percent(870, 0, 1000), 87));
  CHECK(near(to_percent(1023, 0, 1000), 100));
}

static void test_to_percent_uncalibrated() {
  CHECK(std::isnan(to_percent(1500, 1500, 1500)));
  CHECK(std::isnan(to_percent(1500, 1500, 1450)));  // span < MIN_SPAN_MV
  CHECK(std::isnan(to_percent(NAN, 2700, 1300)));
  CHECK(classify(NAN, PLANTS[0]) == Band::UNKNOWN);
  CHECK(std::strcmp(band_text(Band::UNKNOWN), "Calibrate me") == 0);
}

// Every generated plant: each side of each threshold lands in the right band.
static void test_every_plant_boundaries() {
  for (size_t i = 0; i < PLANT_COUNT; i++) {
    const PlantProfile &p = PLANTS[i];
    CHECK(p.too_wet_above > p.happy_above && p.happy_above > p.thirsty_above);
    CHECK_BAND(100.0f, p, TOO_WET);
    // classify() rounds first: x.4 stays in the lower band, x.5+ moves up.
    CHECK_BAND(p.too_wet_above + 0.5f, p, TOO_WET);
    CHECK_BAND(p.too_wet_above + 0.4f, p, GREAT);
    CHECK_BAND(p.too_wet_above, p, GREAT);
    CHECK_BAND(p.happy_above + 0.5f, p, GREAT);
    CHECK_BAND(p.happy_above + 0.4f, p, NEED_WATER);
    CHECK_BAND(p.thirsty_above + 0.5f, p, NEED_WATER);
    CHECK_BAND(p.thirsty_above + 0.4f, p, DRY);
    CHECK_BAND(0.0f, p, DRY);
    CHECK(std::strlen(p.name) <= 16);
    CHECK(std::strpbrk(p.name, "~*^#@$") == nullptr);  // reserved LCD-mirror glyph stand-ins
  }
}

// v1 sketch semantics (raw 0-1023, bands 870/652/500) survive as the default
// plant on a 0-1000 resistive calibration. Bands now resolve at whole %, i.e.
// 10 raw counts, so edges move by < 5 counts (and 652 -> 650): within ADC noise.
static void test_v1_regression() {
  const PlantProfile *d = find_by_hash(PLANTS, PLANT_COUNT, plant_hash(DEFAULT_PLANT_ID));
  CHECK(d != nullptr);
  if (!d) return;
  struct { float raw; Band want; } cases[] = {
      {1023, Band::TOO_WET}, {876, Band::TOO_WET}, {870, Band::GREAT}, {656, Band::GREAT},
      {650, Band::NEED_WATER}, {506, Band::NEED_WATER}, {500, Band::DRY}, {0, Band::DRY},
  };
  for (auto &c : cases) CHECK(classify(to_percent(c.raw, 0, 1000), *d) == c.want);
}

// Float noise at an exact boundary must not flip the band (60.00001 % shows as 60 %).
static void test_boundary_float_noise() {
  const PlantProfile &pothos = *find_by_hash(PLANTS, PLANT_COUNT, plant_hash("pothos"));  // 85/60/40
  CHECK(classify(to_percent(1860, 2700, 1300), pothos) == Band::NEED_WATER);
}

static void test_lookup_and_hash() {
  CHECK(plant_hash("pothos") != plant_hash("monstera"));
  static_assert(plant_hash("") == 2166136261u, "FNV-1a offset basis");
  for (size_t i = 0; i < PLANT_COUNT; i++) {
    CHECK(find_by_hash(PLANTS, PLANT_COUNT, plant_hash(PLANTS[i].id)) == &PLANTS[i]);
    CHECK(find_by_name(PLANTS, PLANT_COUNT, PLANTS[i].name) == &PLANTS[i]);
    for (size_t j = i + 1; j < PLANT_COUNT; j++) CHECK(plant_hash(PLANTS[i].id) != plant_hash(PLANTS[j].id));
  }
  CHECK(find_by_hash(PLANTS, PLANT_COUNT, 0) == nullptr);
  CHECK(find_by_name(PLANTS, PLANT_COUNT, "Nope") == nullptr);
}

static void test_band_text_fits_lcd() {
  const Band all[] = {Band::UNKNOWN, Band::DRY, Band::NEED_WATER, Band::GREAT, Band::TOO_WET};
  for (Band b : all) CHECK(std::strlen(band_text(b)) <= 16);  // 20 cols - 3 glyphs - 1 space
}

int main() {
  test_to_percent_capacitive();
  test_to_percent_resistive();
  test_to_percent_uncalibrated();
  test_every_plant_boundaries();
  test_v1_regression();
  test_boundary_float_noise();
  test_lookup_and_hash();
  test_band_text_fits_lcd();
  std::printf("%d checks, %d failures\n", checks, failures);
  return failures ? 1 : 0;
}
