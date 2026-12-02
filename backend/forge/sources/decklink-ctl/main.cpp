#include <iostream>
#include <vector>
#include <string>
#include <sstream>
#include <cstring>
#include <cstdlib>
#include <cstdint>
#include <iomanip>
#include <mutex>
#include <condition_variable>
#include <chrono>
#include <atomic>
#include "DeckLinkAPI.h"

// ── DeckLink SDK Compatibility Definitions ──────────────────────────────────
#ifndef BMDDeckLinkDuplex
#define BMDDeckLinkDuplex ((BMDDeckLinkAttributeID)0x64757078) // 'dupx'
#endif

// Duplex Configuration ID FourCC 'dupx' (0x64757078)
static const BMDDeckLinkConfigurationID kDeckLinkConfigDuplexMode = (BMDDeckLinkConfigurationID)0x64757078;

// ── JSON Helper ─────────────────────────────────────────────────────────────
std::string escapeJson(const std::string& str) {
    std::ostringstream ss;
    for (char c : str) {
        if (c == '"') ss << "\\\"";
        else if (c == '\\') ss << "\\\\";
        else if (c == '\b') ss << "\\b";
        else if (c == '\f') ss << "\\f";
        else if (c == '\n') ss << "\\n";
        else if (c == '\r') ss << "\\r";
        else if (c == '\t') ss << "\\t";
        else ss << c;
    }
    return ss.str();
}

std::string getDisplayModeString(BMDDisplayMode mode) {
    switch (mode) {
        case bmdModeNTSC: return "NTSC";
        case bmdModeNTSC2398: return "NTSC 23.98";
        case bmdModePAL: return "PAL";
        case bmdModeHD720p50: return "720p50";
        case bmdModeHD720p5994: return "720p59.94";
        case bmdModeHD720p60: return "720p60";
        case bmdModeHD1080p2398: return "1080p23.98";
        case bmdModeHD1080p24: return "1080p24";
        case bmdModeHD1080p25: return "1080p25";
        case bmdModeHD1080p2997: return "1080p29.97";
        case bmdModeHD1080p30: return "1080p30";
        case bmdModeHD1080i50: return "1080i50";
        case bmdModeHD1080i5994: return "1080i59.94";
        case bmdModeHD1080i6000: return "1080i60";
        case bmdModeHD1080p50: return "1080p50";
        case bmdModeHD1080p5994: return "1080p59.94";
        case bmdModeHD1080p6000: return "1080p60";
        case bmdMode2k2398: return "2K 23.98";
        case bmdMode2k24: return "2K 24";
        case bmdMode2k25: return "2K 25";
        case bmdMode4K2160p2398: return "2160p23.98";
        case bmdMode4K2160p24: return "2160p24";
        case bmdMode4K2160p25: return "2160p25";
        case bmdMode4K2160p2997: return "2160p29.97";
        case bmdMode4K2160p30: return "2160p30";
        case bmdMode4K2160p50: return "2160p50";
        case bmdMode4K2160p5994: return "2160p59.94";
        case bmdMode4K2160p60: return "2160p60";
        default: return "";
    }
}

std::string getPixelFormatString(BMDPixelFormat format) {
    switch (format) {
        case bmdFormat8BitYUV: return "8-bit YUV";
        case bmdFormat10BitYUV: return "10-bit YUV";
        case bmdFormat8BitARGB: return "8-bit ARGB";
        case bmdFormat8BitBGRA: return "8-bit BGRA";
        case bmdFormat10BitRGB: return "10-bit RGB";
        case bmdFormat12BitRGB: return "12-bit RGB";
        case bmdFormat12BitRGBLE: return "12-bit RGB LE";
        case bmdFormat10BitRGBXLE: return "10-bit RGBX LE";
        case bmdFormat10BitRGBX: return "10-bit RGBX";
        case bmdFormatH265: return "H.265";
        case bmdFormatDNxHR: return "DNxHR";
        default: return "";
    }
}

std::string getDuplexString(int64_t duplex) {
    switch (duplex) {
        case bmdDuplexFull: return "full";
        case bmdDuplexHalf: return "half";
        case bmdDuplexSimplex: return "simplex";
        case bmdDuplexInactive: return "inactive";
        default: return "unknown";
    }
}

std::string profileIdToCode(int64_t id) {
    if (id <= 0) return "";
    uint32_t u = (uint32_t)id;
    char buf[5];
    buf[0] = (char)((u >> 24) & 0xFF);
    buf[1] = (char)((u >> 16) & 0xFF);
    buf[2] = (char)((u >> 8) & 0xFF);
    buf[3] = (char)(u & 0xFF);
    buf[4] = '\0';
    for (int i = 0; i < 4; ++i) {
        if ((unsigned char)buf[i] < 0x20 || (unsigned char)buf[i] > 0x7E) {
            return "";
        }
    }
    return std::string(buf);
}

int64_t parseProfileId(const std::string& val) {
    if (val.empty()) return 0;
    if (val.length() == 4) {
        bool allPrintable = true;
        for (size_t i = 0; i < 4; ++i) {
            unsigned char c = (unsigned char)val[i];
            if (c < 0x20 || c > 0x7E || (c >= '0' && c <= '9' && i == 0 && val == "0000")) {
                allPrintable = false;
                break;
            }
        }
        // Treat pure 4-char FourCC (e.g. "2dhd", "1dfd", "4dhd") as FourCC if it has any letter
        bool hasAlpha = false;
        for (size_t i = 0; i < 4; ++i) {
            char c = val[i];
            if ((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z')) {
                hasAlpha = true;
                break;
            }
        }
        if (allPrintable && hasAlpha) {
            return ((int64_t)(unsigned char)val[0] << 24) |
                   ((int64_t)(unsigned char)val[1] << 16) |
                   ((int64_t)(unsigned char)val[2] << 8) |
                   ((int64_t)(unsigned char)val[3]);
        }
    }
    try {
        return std::stoll(val);
    } catch (...) {
        return 0;
    }
}

class ProfileActivationCallback : public IDeckLinkProfileCallback {
public:
    ProfileActivationCallback() : m_refCount(1), m_activated(false) {}

    HRESULT QueryInterface(REFIID iid, LPVOID* ppv) override {
        if (!ppv) return E_POINTER;
        *ppv = nullptr;
        CFUUIDBytes iunknown = IID_IUnknown;
        CFUUIDBytes icb = IID_IDeckLinkProfileCallback;
        if (std::memcmp(&iid, &iunknown, sizeof(CFUUIDBytes)) == 0 ||
            std::memcmp(&iid, &icb, sizeof(CFUUIDBytes)) == 0) {
            *ppv = static_cast<IDeckLinkProfileCallback*>(this);
            AddRef();
            return S_OK;
        }
        return E_NOINTERFACE;
    }

    ULONG AddRef(void) override {
        return ++m_refCount;
    }

    ULONG Release(void) override {
        ULONG newCount = --m_refCount;
        if (newCount == 0) delete this;
        return newCount;
    }

    HRESULT ProfileChanging(IDeckLinkProfile* /*profileToBeActivated*/, bool /*streamsWillBeForcedToStop*/) override {
        return S_OK;
    }

    HRESULT ProfileActivated(IDeckLinkProfile* /*activatedProfile*/) override {
        {
            std::lock_guard<std::mutex> lock(m_mutex);
            m_activated = true;
        }
        m_cv.notify_all();
        return S_OK;
    }

    bool waitForActivation(int timeoutMs) {
        std::unique_lock<std::mutex> lock(m_mutex);
        return m_cv.wait_for(lock, std::chrono::milliseconds(timeoutMs), [this]() { return m_activated; });
    }

private:
    virtual ~ProfileActivationCallback() {}
    std::atomic<ULONG> m_refCount;
    std::mutex m_mutex;
    std::condition_variable m_cv;
    bool m_activated;
};

std::string getVideoConnectionName(int64_t conn) {
    if (conn == bmdVideoConnectionSDI) return "sdi";
    if (conn == bmdVideoConnectionHDMI) return "hdmi";
    if (conn == bmdVideoConnectionOpticalSDI) return "optical_sdi";
    if (conn == bmdVideoConnectionComponent) return "component";
    if (conn == bmdVideoConnectionComposite) return "composite";
    if (conn == bmdVideoConnectionSVideo) return "svideo";
    return "";
}

int64_t parseVideoConnection(const std::string& connStr) {
    if (connStr.empty() || connStr == "auto" || connStr == "none") return 0;
    if (connStr == "sdi") return (int64_t)bmdVideoConnectionSDI;
    if (connStr == "hdmi") return (int64_t)bmdVideoConnectionHDMI;
    if (connStr == "optical_sdi") return (int64_t)bmdVideoConnectionOpticalSDI;
    if (connStr == "component") return (int64_t)bmdVideoConnectionComponent;
    if (connStr == "composite") return (int64_t)bmdVideoConnectionComposite;
    if (connStr == "svideo") return (int64_t)bmdVideoConnectionSVideo;
    try {
        return std::stoll(connStr);
    } catch (...) {
        return 0;
    }
}

// ── Commands ────────────────────────────────────────────────────────────────

int cmdList() {
    IDeckLinkIterator* iterator = CreateDeckLinkIteratorInstance();
    if (!iterator) {
        std::cout << "{\"success\":false,\"error\":\"Could not create DeckLink iterator. libDeckLinkAPI.so not found or kernel driver bmd-io not loaded.\",\"devices\":[]}\n";
        return 1;
    }

    std::ostringstream json;
    json << "{\"success\":true,\"devices\":[";

    IDeckLink* deckLink = nullptr;
    int deviceIndex = 0;
    bool first = true;

    while (iterator->Next(&deckLink) == S_OK) {
        if (!first) json << ",";
        first = false;

        const char* deviceNameStr = nullptr;
        deckLink->GetDisplayName(&deviceNameStr);
        std::string displayName = deviceNameStr ? deviceNameStr : "Unknown DeckLink Device";
        if (deviceNameStr) free((void*)deviceNameStr);

        const char* modelNameStr = nullptr;
        deckLink->GetModelName(&modelNameStr);
        std::string modelName = modelNameStr ? modelNameStr : displayName;
        if (modelNameStr) free((void*)modelNameStr);

        int64_t persistentId = 0;
        int64_t topoId = 0;
        int64_t deviceGroupId = 0;
        int64_t subDeviceIndex = 0;
        int64_t numSubDevices = 1;
        int64_t profileId = 0;
        int64_t duplex = 0;
        bool supportsFullDuplex = false;
        bool supportsInternalKeying = false;
        int64_t videoInputConnections = 0;
        int64_t videoOutputConnections = 0;
        int64_t videoIOSupport = 0;
        bool hasVideoIOSupportAttr = false;

        IDeckLinkProfileAttributes* attr = nullptr;
        if (deckLink->QueryInterface(IID_IDeckLinkProfileAttributes, (void**)&attr) == S_OK) {
            attr->GetInt(BMDDeckLinkPersistentID, &persistentId);
            attr->GetInt(BMDDeckLinkTopologicalID, &topoId);
            attr->GetInt(BMDDeckLinkDeviceGroupID, &deviceGroupId);
            attr->GetInt(BMDDeckLinkSubDeviceIndex, &subDeviceIndex);
            attr->GetInt(BMDDeckLinkNumberOfSubDevices, &numSubDevices);
            attr->GetInt(BMDDeckLinkProfileID, &profileId);
            attr->GetInt(BMDDeckLinkDuplex, &duplex);
            supportsFullDuplex = (duplex == bmdDuplexFull || duplex == bmdDuplexHalf);
            attr->GetFlag(BMDDeckLinkSupportsInternalKeying, &supportsInternalKeying);
            attr->GetInt(BMDDeckLinkVideoInputConnections, &videoInputConnections);
            attr->GetInt(BMDDeckLinkVideoOutputConnections, &videoOutputConnections);
            if (attr->GetInt(BMDDeckLinkVideoIOSupport, &videoIOSupport) == S_OK) {
                hasVideoIOSupportAttr = true;
            }
            attr->Release();
        }

        if (!hasVideoIOSupportAttr) {
            if (videoInputConnections > 0) videoIOSupport |= bmdDeviceSupportsCapture;
            if (videoOutputConnections > 0) videoIOSupport |= bmdDeviceSupportsPlayback;
        }
        bool supportsCapture = ((videoIOSupport & bmdDeviceSupportsCapture) != 0) && (duplex != bmdDuplexInactive);
        bool supportsPlayback = ((videoIOSupport & bmdDeviceSupportsPlayback) != 0) && (duplex != bmdDuplexInactive);

        std::ostringstream availProfilesJson;
        availProfilesJson << "[";
        bool firstProfile = true;
        IDeckLinkProfileManager* profileMgr = nullptr;
        if (deckLink->QueryInterface(IID_IDeckLinkProfileManager, (void**)&profileMgr) == S_OK && profileMgr) {
            IDeckLinkProfileIterator* profIter = nullptr;
            if (profileMgr->GetProfiles(&profIter) == S_OK && profIter) {
                IDeckLinkProfile* prof = nullptr;
                while (profIter->Next(&prof) == S_OK && prof) {
                    int64_t pId = 0;
                    int64_t pDuplex = 0;
                    bool isActive = false;
                    prof->IsActive(&isActive);
                    IDeckLinkProfileAttributes* pAttr = nullptr;
                    if (prof->QueryInterface(IID_IDeckLinkProfileAttributes, (void**)&pAttr) == S_OK && pAttr) {
                        pAttr->GetInt(BMDDeckLinkProfileID, &pId);
                        pAttr->GetInt(BMDDeckLinkDuplex, &pDuplex);
                        pAttr->Release();
                    }
                    if (pDuplex == bmdDuplexFull) {
                        supportsFullDuplex = true;
                    }
                    if (!firstProfile) availProfilesJson << ",";
                    firstProfile = false;
                    availProfilesJson << "{"
                                      << "\"profile_id\":" << pId << ","
                                      << "\"code\":\"" << escapeJson(profileIdToCode(pId)) << "\","
                                      << "\"duplex_mode\":\"" << getDuplexString(pDuplex) << "\","
                                      << "\"is_active\":" << (isActive ? "true" : "false")
                                      << "}";
                    prof->Release();
                }
                profIter->Release();
            }
            profileMgr->Release();
        }
        availProfilesJson << "]";

        bool signalLocked = false;
        int64_t detectedMode = 0;
        int64_t detectedPixelFormat = 0;

        IDeckLinkStatus* status = nullptr;
        if (deckLink->QueryInterface(IID_IDeckLinkStatus, (void**)&status) == S_OK) {
            status->GetFlag(bmdDeckLinkStatusVideoInputSignalLocked, &signalLocked);
            status->GetInt(bmdDeckLinkStatusDetectedVideoInputMode, &detectedMode);
            status->GetInt(bmdDeckLinkStatusCurrentVideoInputPixelFormat, &detectedPixelFormat);
            status->Release();
        }

        int64_t currentVideoInputConn = 0;
        int64_t currentVideoOutputConn = 0;
        IDeckLinkConfiguration* cfg = nullptr;
        if (deckLink->QueryInterface(IID_IDeckLinkConfiguration, (void**)&cfg) == S_OK) {
            cfg->GetInt(bmdDeckLinkConfigVideoInputConnection, &currentVideoInputConn);
            cfg->GetInt(bmdDeckLinkConfigVideoOutputConnection, &currentVideoOutputConn);
            cfg->Release();
        }

        json << "{"
             << "\"index\":" << deviceIndex << ","
             << "\"display_name\":\"" << escapeJson(displayName) << "\","
             << "\"model_name\":\"" << escapeJson(modelName) << "\","
             << "\"persistent_id\":" << persistentId << ","
             << "\"topological_id\":" << topoId << ","
             << "\"device_group_id\":" << deviceGroupId << ","
             << "\"sub_device_index\":" << subDeviceIndex << ","
             << "\"num_sub_devices\":" << numSubDevices << ","
             << "\"profile_id\":" << profileId << ","
             << "\"profile_code\":\"" << escapeJson(profileIdToCode(profileId)) << "\","
             << "\"duplex_mode\":\"" << getDuplexString(duplex) << "\","
             << "\"supports_full_duplex\":" << (supportsFullDuplex ? "true" : "false") << ","
             << "\"supports_capture\":" << (supportsCapture ? "true" : "false") << ","
             << "\"supports_playback\":" << (supportsPlayback ? "true" : "false") << ","
             << "\"available_profiles\":" << availProfilesJson.str() << ","
             << "\"supports_internal_keying\":" << (supportsInternalKeying ? "true" : "false") << ","
             << "\"video_input_connections\":" << videoInputConnections << ","
             << "\"video_output_connections\":" << videoOutputConnections << ","
             << "\"current_video_input_connection\":\"" << escapeJson(getVideoConnectionName(currentVideoInputConn)) << "\","
             << "\"current_video_output_connection\":\"" << escapeJson(getVideoConnectionName(currentVideoOutputConn)) << "\","
             << "\"signal_locked\":" << (signalLocked ? "true" : "false") << ","
             << "\"detected_mode\":\"" << escapeJson(getDisplayModeString((BMDDisplayMode)detectedMode)) << "\","
             << "\"detected_pixel_format\":\"" << escapeJson(getPixelFormatString((BMDPixelFormat)detectedPixelFormat)) << "\""
             << "}";

        deckLink->Release();
        deviceIndex++;
    }

    json << "]}";
    iterator->Release();

    std::cout << json.str() << "\n";
    return 0;
}

int cmdStatus(int targetDeviceIndex, int64_t targetPersistentId) {
    IDeckLinkIterator* iterator = CreateDeckLinkIteratorInstance();
    if (!iterator) {
        std::cout << "{\"success\":false,\"error\":\"DeckLink driver not loaded.\"}\n";
        return 1;
    }

    IDeckLink* deckLink = nullptr;
    int currentIndex = 0;
    bool found = false;

    while (iterator->Next(&deckLink) == S_OK) {
        int64_t pId = 0;
        IDeckLinkProfileAttributes* attr = nullptr;
        if (deckLink->QueryInterface(IID_IDeckLinkProfileAttributes, (void**)&attr) == S_OK) {
            attr->GetInt(BMDDeckLinkPersistentID, &pId);
            attr->Release();
        }

        if ((targetPersistentId != 0 && pId == targetPersistentId) ||
            (targetPersistentId == 0 && currentIndex == targetDeviceIndex)) {
            found = true;
            break;
        }

        deckLink->Release();
        currentIndex++;
    }
    iterator->Release();

    if (!found || !deckLink) {
        std::cout << "{\"success\":false,\"error\":\"Device not found.\"}\n";
        return 1;
    }

    const char* deviceNameStr = nullptr;
    deckLink->GetDisplayName(&deviceNameStr);
    std::string displayName = deviceNameStr ? deviceNameStr : "Unknown Device";
    if (deviceNameStr) free((void*)deviceNameStr);

    bool signalLocked = false;
    int64_t detectedMode = 0;
    int64_t detectedPixelFormat = 0;

    IDeckLinkStatus* status = nullptr;
    if (deckLink->QueryInterface(IID_IDeckLinkStatus, (void**)&status) == S_OK) {
        status->GetFlag(bmdDeckLinkStatusVideoInputSignalLocked, &signalLocked);
        status->GetInt(bmdDeckLinkStatusDetectedVideoInputMode, &detectedMode);
        status->GetInt(bmdDeckLinkStatusCurrentVideoInputPixelFormat, &detectedPixelFormat);
        status->Release();
    }

    int64_t currentVideoInputConn = 0;
    int64_t currentVideoOutputConn = 0;
    IDeckLinkConfiguration* cfg = nullptr;
    if (deckLink->QueryInterface(IID_IDeckLinkConfiguration, (void**)&cfg) == S_OK) {
        cfg->GetInt(bmdDeckLinkConfigVideoInputConnection, &currentVideoInputConn);
        cfg->GetInt(bmdDeckLinkConfigVideoOutputConnection, &currentVideoOutputConn);
        cfg->Release();
    }

    std::cout << "{"
              << "\"success\":true,"
              << "\"device_index\":" << currentIndex << ","
              << "\"display_name\":\"" << escapeJson(displayName) << "\","
              << "\"current_video_input_connection\":\"" << escapeJson(getVideoConnectionName(currentVideoInputConn)) << "\","
              << "\"current_video_output_connection\":\"" << escapeJson(getVideoConnectionName(currentVideoOutputConn)) << "\","
              << "\"signal_locked\":" << (signalLocked ? "true" : "false") << ","
              << "\"detected_mode\":\"" << escapeJson(getDisplayModeString((BMDDisplayMode)detectedMode)) << "\","
              << "\"detected_pixel_format\":\"" << escapeJson(getPixelFormatString((BMDPixelFormat)detectedPixelFormat)) << "\""
              << "}\n";

    deckLink->Release();
    return 0;
}

int cmdConfigure(
    int targetDeviceIndex,
    int64_t targetPersistentId,
    const std::string& profileStr,
    const std::string& duplexMode,
    int64_t defaultVideoMode,
    int64_t videoInputConnection,
    int64_t videoOutputConnection
) {
    IDeckLinkIterator* iterator = CreateDeckLinkIteratorInstance();
    if (!iterator) {
        std::cout << "{\"success\":false,\"error\":\"DeckLink driver not loaded.\"}\n";
        return 1;
    }

    IDeckLink* deckLink = nullptr;
    int currentIndex = 0;
    bool found = false;

    while (iterator->Next(&deckLink) == S_OK) {
        int64_t pId = 0;
        IDeckLinkProfileAttributes* attr = nullptr;
        if (deckLink->QueryInterface(IID_IDeckLinkProfileAttributes, (void**)&attr) == S_OK) {
            attr->GetInt(BMDDeckLinkPersistentID, &pId);
            attr->Release();
        }

        if ((targetPersistentId != 0 && pId == targetPersistentId) ||
            (targetPersistentId == 0 && currentIndex == targetDeviceIndex)) {
            found = true;
            break;
        }

        deckLink->Release();
        currentIndex++;
    }
    iterator->Release();

    if (!found || !deckLink) {
        std::cout << "{\"success\":false,\"error\":\"Device not found.\"}\n";
        return 1;
    }

    bool configChanged = false;
    std::string errMsg;

    // 1. Hardware Profile / Duplex switching via IDeckLinkProfileManager
    if (!profileStr.empty() || !duplexMode.empty()) {
        IDeckLinkProfileManager* profileMgr = nullptr;
        if (deckLink->QueryInterface(IID_IDeckLinkProfileManager, (void**)&profileMgr) != S_OK || !profileMgr) {
            errMsg = "Device does not support IDeckLinkProfileManager profile switching.";
        } else {
            IDeckLinkProfile* targetProfile = nullptr;
            if (!profileStr.empty()) {
                int64_t targetProfId = parseProfileId(profileStr);
                if (targetProfId <= 0 || profileMgr->GetProfile((BMDProfileID)targetProfId, &targetProfile) != S_OK || !targetProfile) {
                    errMsg = "Requested profile '" + profileStr + "' is not available on this device.";
                }
            } else {
                int64_t desiredDuplex = -1;
                if (duplexMode == "full") desiredDuplex = (int64_t)bmdDuplexFull;
                else if (duplexMode == "half" || duplexMode == "simplex") desiredDuplex = (int64_t)bmdDuplexHalf;

                if (desiredDuplex < 0) {
                    errMsg = "Unsupported duplex mode '" + duplexMode + "'. Use --profile=<code|id> with an available profile.";
                } else {
                    IDeckLinkProfileIterator* profIter = nullptr;
                    if (profileMgr->GetProfiles(&profIter) == S_OK && profIter) {
                        IDeckLinkProfile* cand = nullptr;
                        while (profIter->Next(&cand) == S_OK && cand) {
                            int64_t pDuplex = 0;
                            IDeckLinkProfileAttributes* pAttr = nullptr;
                            if (cand->QueryInterface(IID_IDeckLinkProfileAttributes, (void**)&pAttr) == S_OK && pAttr) {
                                pAttr->GetInt(BMDDeckLinkDuplex, &pDuplex);
                                pAttr->Release();
                            }
                            if (pDuplex == desiredDuplex) {
                                targetProfile = cand;
                                break;
                            }
                            cand->Release();
                        }
                        profIter->Release();
                    }
                    if (!targetProfile) {
                        errMsg = "No hardware profile matching duplex='" + duplexMode + "' was found on this device.";
                    }
                }
            }

            if (targetProfile) {
                bool alreadyActive = false;
                targetProfile->IsActive(&alreadyActive);
                if (!alreadyActive) {
                    ProfileActivationCallback* cb = new ProfileActivationCallback();
                    profileMgr->SetCallback(cb);
                    HRESULT actRes = targetProfile->SetActive();
                    if (actRes != S_OK) {
                        std::ostringstream ess;
                        ess << "SetActive failed (HRESULT 0x" << std::hex << actRes << "). Ensure no streams are open on paired SDI ports.";
                        errMsg = ess.str();
                    } else {
                        cb->waitForActivation(3000);
                        configChanged = true;
                    }
                    profileMgr->SetCallback(nullptr);
                    cb->Release();
                }
                targetProfile->Release();
            }
            profileMgr->Release();
        }
    }

    // 2. Port-level IDeckLinkConfiguration (video connection / default output mode)
    if (errMsg.empty() && (defaultVideoMode > 0 || videoInputConnection > 0 || videoOutputConnection > 0)) {
        IDeckLinkConfiguration* config = nullptr;
        if (deckLink->QueryInterface(IID_IDeckLinkConfiguration, (void**)&config) != S_OK || !config) {
            errMsg = "Could not obtain IDeckLinkConfiguration interface.";
        } else {
            bool portModified = false;
            if (defaultVideoMode > 0) {
                HRESULT res = config->SetInt(bmdDeckLinkConfigDefaultVideoOutputMode, defaultVideoMode);
                if (res != S_OK) {
                    std::ostringstream ess;
                    ess << "Failed to set default output video mode (HRESULT 0x" << std::hex << res << ").";
                    errMsg = ess.str();
                } else {
                    portModified = true;
                }
            }

            if (errMsg.empty() && videoInputConnection > 0) {
                HRESULT res = config->SetInt(bmdDeckLinkConfigVideoInputConnection, videoInputConnection);
                if (res != S_OK) {
                    std::ostringstream ess;
                    ess << "Failed to set video input connection (HRESULT 0x" << std::hex << res << ").";
                    errMsg = ess.str();
                } else {
                    portModified = true;
                }
            }

            if (errMsg.empty() && videoOutputConnection > 0) {
                HRESULT res = config->SetInt(bmdDeckLinkConfigVideoOutputConnection, videoOutputConnection);
                if (res != S_OK) {
                    std::ostringstream ess;
                    ess << "Failed to set video output connection (HRESULT 0x" << std::hex << res << ").";
                    errMsg = ess.str();
                } else {
                    portModified = true;
                }
            }

            if (errMsg.empty() && portModified) {
                HRESULT writeRes = config->WriteConfigurationToPreferences();
                if (writeRes != S_OK) {
                    std::ostringstream ess;
                    ess << "Configuration updated but failed to persist to preferences (HRESULT 0x" << std::hex << writeRes << ").";
                    errMsg = ess.str();
                } else {
                    configChanged = true;
                }
            }
            config->Release();
        }
    }

    deckLink->Release();

    if (!errMsg.empty()) {
        std::cout << "{\"success\":false,\"error\":\"" << escapeJson(errMsg) << "\",\"changed\":" << (configChanged ? "true" : "false") << "}\n";
        return 1;
    }

    std::cout << "{\"success\":true,\"message\":\"Configuration applied successfully.\",\"changed\":" << (configChanged ? "true" : "false") << "}\n";
    return 0;
}

int main(int argc, char** argv) {
    if (argc < 2 || std::string(argv[1]) == "--help" || std::string(argv[1]) == "-h") {
        std::cout << "Usage: decklink-ctl <command> [options]\n\n"
                  << "Commands:\n"
                  << "  list                          List all connected DeckLink devices in JSON format\n"
                  << "  status --device=<idx|pId>     Get real-time signal and telemetry status for a device\n"
                  << "  configure --device=<idx> ...  Apply profile or port configuration to a DeckLink device\n"
                  << "  --version, -v, version        Print utility version and DeckLink SDK report\n";
        return 0;
    }

    std::string cmd = argv[1];

    if (cmd == "--version" || cmd == "-v" || cmd == "version") {
        #ifdef DECKLINK_SDK_VERSION
        std::string sdkVer = DECKLINK_SDK_VERSION;
        #elif defined(BLACKMAGIC_DECKLINK_API_VERSION)
        std::stringstream sdkVerSs;
        uint32_t rawHex = BLACKMAGIC_DECKLINK_API_VERSION;
        uint32_t major = (rawHex >> 24) & 0xFF;
        uint32_t minor = (rawHex >> 16) & 0xFF;
        uint32_t patch = (rawHex >> 8) & 0xFF;
        sdkVerSs << major << "." << minor;
        if (patch) sdkVerSs << "." << patch;
        std::string sdkVer = sdkVerSs.str();
        #else
        std::string sdkVer = "Native SDK";
        #endif

        std::cout << "decklink-ctl v1.1.0 (Blackmagic DeckLink Orchestrator for ffmpeg-gui)\n"
                  << "DeckLink API Version: " << sdkVer << "\n"
                  << "Build Date: " << __DATE__ << " " << __TIME__ << "\n"
                  << "Architecture: Linux x86_64 / C++11\n"
                  << "Features: Device Discovery, IDeckLinkProfileManager Switching, WriteConfigurationToPreferences, Video Input Switching, Real-time Signal Lock\n";
        return 0;
    }

    if (cmd == "list") {
        return cmdList();
    }

    if (cmd == "status") {
        int deviceIndex = 0;
        int64_t persistentId = 0;
        for (int i = 2; i < argc; ++i) {
            std::string arg = argv[i];
            if (arg.rfind("--device=", 0) == 0) {
                std::string val = arg.substr(9);
                if (val.length() > 6) persistentId = std::stoll(val);
                else deviceIndex = std::stoi(val);
            }
        }
        return cmdStatus(deviceIndex, persistentId);
    }

    if (cmd == "configure") {
        int deviceIndex = 0;
        int64_t persistentId = 0;
        std::string profileStr;
        std::string duplex;
        int64_t defaultMode = 0;
        int64_t videoInputConn = 0;
        int64_t videoOutputConn = 0;

        for (int i = 2; i < argc; ++i) {
            std::string arg = argv[i];
            if (arg.rfind("--device=", 0) == 0) {
                std::string val = arg.substr(9);
                if (val.length() > 6) persistentId = std::stoll(val);
                else deviceIndex = std::stoi(val);
            } else if (arg.rfind("--profile=", 0) == 0) {
                profileStr = arg.substr(10);
            } else if (arg.rfind("--duplex=", 0) == 0) {
                duplex = arg.substr(9);
            } else if (arg.rfind("--default-mode=", 0) == 0) {
                defaultMode = std::stoll(arg.substr(15));
            } else if (arg.rfind("--video-input-connection=", 0) == 0) {
                videoInputConn = parseVideoConnection(arg.substr(25));
            } else if (arg.rfind("--video-output-connection=", 0) == 0) {
                videoOutputConn = parseVideoConnection(arg.substr(26));
            } else if (arg.rfind("--connection=", 0) == 0) {
                videoInputConn = parseVideoConnection(arg.substr(13));
            }
        }
        return cmdConfigure(deviceIndex, persistentId, profileStr, duplex, defaultMode, videoInputConn, videoOutputConn);
    }

    std::cout << "{\"success\":false,\"error\":\"Unknown command: " << escapeJson(cmd) << "\"}\n";
    return 1;
}
