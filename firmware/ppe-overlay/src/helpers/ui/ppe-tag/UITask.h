#pragma once
// PPE tag UI: wraps upstream's companion-orig UITask unchanged and adds the
// PPE behaviour. No upstream file is edited; the build picks this header
// instead of companion-orig's via the -I flag in variants/ppe_tag.
#define UITask CompanionUITask
#include "../companion-orig/UITask.h"
#undef UITask

#ifndef PPE_CHANNEL_IDX
  #define PPE_CHANNEL_IDX 1          // private channel slot set up from the app
#endif
#ifndef PPE_POS_INTERVAL_SECS
  #define PPE_POS_INTERVAL_SECS 600  // parked: one fix every 10 minutes
#endif
#define PPE_DATA_TYPE_POS  0xFF01    // dev range until registered upstream
#define PPE_DATA_TYPE_POLL 0xFF02
#define PPE_DATA_TYPE_SOS  0xFF03

class UITask : public CompanionUITask {
  SensorManager* _ppe_sensors = nullptr;
  BaseChatMesh*  _ppe_mesh = nullptr;
  unsigned long  _ppe_next_pos = 0;
  bool           _ppe_poll_pending = false;
  void ppeSendPos();
  void ppeSendSos();
#ifdef PPE_UPSTREAM_BUTTON_HOOKS
protected:
  // Needs upstream's companion-orig handlers to be protected virtual (a small upstream PR).
  void handleButtonLongPress() override { ppeSendSos(); }   // SOS instead of power-off
#endif
public:
  UITask(mesh::MainBoard* board, DisplayDriver* display = NULL) : CompanionUITask(board, display) { }
  void begin(DisplayDriver* display, SensorManager* sensors, NodePrefs* node_prefs, MultiSerialInterface* serial,
             BaseChatMesh* mesh, uint32_t ble_pin, const char* ver, const char* build_date);
  void loop() override;
  void onChannelDataRecv(mesh::Packet *pkt, const mesh::GroupChannel &channel, uint16_t data_type,
                         const uint8_t *data, size_t data_len) override;
};
