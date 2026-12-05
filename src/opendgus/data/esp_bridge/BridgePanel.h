#pragma once
#include "OpenDGUS.h"
#include <time.h>

// Local display helpers; never call these while the bridge owns the UART.
namespace BridgePanel {
inline bool setClock(DGUS &panel, const tm &local) {
  if (local.tm_year < 100 || local.tm_year > 199) return false;
  const uint16_t words[] = {0x5AA5,
    uint16_t(((local.tm_year-100)<<8)|(local.tm_mon+1)),
    uint16_t((local.tm_mday<<8)|local.tm_hour),
    uint16_t((local.tm_min<<8)|local.tm_sec)};
  panel.writeWords(0x009C,words,4);
  return true;
}

// Send DGUS Unicode (BMP) with full padding; invalid or non-BMP bytes display as '?'.
// words is the project's unicode text variable length (in words).
inline void text(DGUS &panel, uint16_t vp, const String &value, uint8_t words) {
  const uint8_t *p = reinterpret_cast<const uint8_t*>(value.c_str());
  const unsigned len = value.length();
  unsigned at = 0;
  for (unsigned offset = 0; offset < words; offset += 16) {
    uint16_t chunk[16];
    const unsigned n = min(16u, words-offset);
    for (unsigned i = 0; i < n; ++i) {
      if (at >= len) { chunk[i]=0xffff; continue; }
      unsigned c = p[at++];
      if (c < 0x80) { chunk[i]=uint16_t(c); continue; }
      const unsigned count = c>=0xc2 && c<=0xdf ? 1 : c>=0xe0 && c<=0xef ? 2 : c>=0xf0 && c<=0xf4 ? 3 : 0;
      uint32_t cp = c & (0x7f >> (count+1));
      unsigned read = 0;
      while (read < count && at < len && (p[at]&0xc0)==0x80) {
        cp=(cp<<6)|(p[at++]&0x3f); ++read;
      }
      const uint32_t minCp = count==1 ? 0x80 : count==2 ? 0x800 : 0x10000;
      chunk[i]=(count && read==count && cp>=minCp && cp<0xffff && !(cp>=0xd800 && cp<=0xdfff)) ? uint16_t(cp) : '?';
    }
    panel.writeWords(vp+offset,chunk,n);
  }
  if (!words) return;
}

constexpr uint16_t KeyBackspace=8, KeyDone=13, KeyCancel=27, KeyNextLayout=0x0100;
}
