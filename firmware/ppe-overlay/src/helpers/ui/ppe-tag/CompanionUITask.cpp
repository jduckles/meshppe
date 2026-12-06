// Compiles upstream's companion-orig UITask.cpp, unchanged, under the name
// CompanionUITask. target.h is pulled in first, outside the rename, because it
// includes <UITask.h> (this folder's wrapper) and declares the real ui_task.
#include "UITask.h"
#include "target.h"
#define UITask CompanionUITask
#include "../companion-orig/UITask.cpp"
#undef UITask
