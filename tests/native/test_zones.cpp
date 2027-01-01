// Host tests for src/soilbot/zones.h (registry + LCD renderer).
// Build: g++ -std=c++17 -Wall -Wextra -Werror -I src -I generated tests/native/test_zones.cpp -o /tmp/test_zones
#include <cstdio>
#include <cstring>

#include "soilbot/zones.h"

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
#define CHECK_ROW(rows, i, want)                                                           \
  do {                                                                                     \
    CHECK(std::strcmp((rows)[i], (want)) == 0);                                            \
    if (std::strcmp((rows)[i], (want)) != 0) std::fprintf(stderr, "  got  [%s]\n  want [%s]\n", (rows)[i], (want)); \
  } while (0)

static const PlantProfile &plant(const char *id) { return plant_or_default(plant_hash(id)); }

static void all_rows_are_20_cols(char rows[LCD_ROWS][LCD_COLS + 1]) {
  for (int r = 0; r < LCD_ROWS; r++) CHECK(std::strlen(rows[r]) == LCD_COLS);
}

static void test_boot_screen() {
  Registry reg;
  char rows[LCD_ROWS][LCD_COLS + 1];
  render_lcd(reg, rows, true);
  CHECK_ROW(rows, 0, "$$$$$$$$$$$$$$$$$$$$");
  CHECK_ROW(rows, 1, "SoilBot is online @!");
  CHECK_ROW(rows, 3, "********************");
  all_rows_are_20_cols(rows);
}

static void test_zone_page() {
  Registry reg;
  reg.publish(0, "z1", plant("pothos"), 1432, 61);  // pothos: 85/60/40
  char rows[LCD_ROWS][LCD_COLS + 1];
  render_lcd(reg, rows, true);
  CHECK_ROW(rows, 0, "-- Pothos (z1) -----");
  CHECK_ROW(rows, 1, "Moisture: 61%       ");
  CHECK_ROW(rows, 2, "*** Doing great     ");
  CHECK_ROW(rows, 3, "zone 1/1     1432 mV");
  all_rows_are_20_cols(rows);

  render_lcd(reg, rows, false);  // real glyph bytes for the LCD
  CHECK(rows[2][0] == G_FLOWER && rows[2][1] == G_FLOWER && rows[2][2] == G_FLOWER);
}

static void test_longest_name_and_text_fit() {
  Registry reg;
  reg.publish(7, "z8", plant("boston_fern"), 3300, 0);
  char rows[LCD_ROWS][LCD_COLS + 1];
  render_lcd(reg, rows, true);
  CHECK_ROW(rows, 0, "-- Boston Fern (z8) ");
  CHECK_ROW(rows, 2, "### Dry as bones!   ");
  all_rows_are_20_cols(rows);
  reg.publish(7, "z8", plant("boston_fern"), 0, 100);
  render_lcd(reg, rows, true);
  CHECK_ROW(rows, 2, "~~~ Too much water! ");
}

static void test_uncalibrated() {
  Registry reg;
  reg.publish(0, "z1", plant("default"), NAN, NAN);
  char rows[LCD_ROWS][LCD_COLS + 1];
  render_lcd(reg, rows, true);
  CHECK_ROW(rows, 1, "Moisture: --        ");
  CHECK_ROW(rows, 2, "??? Calibrate me    ");
  CHECK_ROW(rows, 3, "zone 1/1       -- mV");
}

static void test_paging_sparse_zones() {
  Registry reg;
  reg.publish(2, "z3", plant("cactus"), 2000, 50);
  reg.publish(5, "z6", plant("basil"), 2000, 50);
  CHECK(reg.count() == 2);
  char rows[LCD_ROWS][LCD_COLS + 1];
  render_lcd(reg, rows, true);
  CHECK(std::strstr(rows[0], "(z3)") != nullptr);
  CHECK(std::strstr(rows[3], "zone 1/2") != nullptr);
  reg.next_page();
  render_lcd(reg, rows, true);
  CHECK(std::strstr(rows[0], "(z6)") != nullptr);
  CHECK(std::strstr(rows[3], "zone 2/2") != nullptr);
  reg.next_page();
  render_lcd(reg, rows, true);
  CHECK(std::strstr(rows[0], "(z3)") != nullptr);  // wraps
  // same % -> different band per plant
  CHECK(reg.page_zone(0)->band == Band::GREAT);       // cactus 65/35/15
  CHECK(reg.page_zone(1)->band == Band::NEED_WATER);  // basil 88/65/45
}

static void test_out_of_range_index_ignored() {
  Registry reg;
  reg.publish(-1, "zx", plant("default"), 1, 1);
  reg.publish(MAX_ZONES, "zx", plant("default"), 1, 1);
  CHECK(reg.count() == 0);
}

static void test_unknown_hash_falls_back_to_default() {
  CHECK(std::strcmp(plant_or_default(0).id, DEFAULT_PLANT_ID) == 0);
  CHECK(std::strcmp(plant_or_default(12345).id, DEFAULT_PLANT_ID) == 0);
  CHECK(std::strcmp(plant_or_default(plant_hash("tomato")).id, "tomato") == 0);
}

int main() {
  test_boot_screen();
  test_zone_page();
  test_longest_name_and_text_fit();
  test_uncalibrated();
  test_paging_sparse_zones();
  test_out_of_range_index_ignored();
  test_unknown_hash_falls_back_to_default();
  std::printf("%d checks, %d failures\n", checks, failures);
  return failures ? 1 : 0;
}
