import React, { createContext, useCallback, useContext, useMemo, useState } from 'react';

const PersistentMapContext = createContext({
  slotRect: null,
  isSlotActive: false,
  mapProps: { trucks: [], onRefresh: null, isRefreshing: false },
  registerSlot: () => () => {},
  updateSlotRect: () => {},
  setMapProps: () => {},
});

export function PersistentMapProvider({ children }) {
  const [slotRect, setSlotRect] = useState(null);
  const [isSlotActive, setIsSlotActive] = useState(false);
  const [mapProps, setMapProps] = useState({
    trucks: [],
    onRefresh: null,
    isRefreshing: false,
  });

  const registerSlot = useCallback((active) => {
    setIsSlotActive(Boolean(active));
    if (!active) {
      setSlotRect(null);
    }
  }, []);

  const updateSlotRect = useCallback((rect) => {
    setSlotRect((prev) => {
      if (
        prev &&
        rect &&
        prev.top === rect.top &&
        prev.left === rect.left &&
        prev.width === rect.width &&
        prev.height === rect.height
      ) {
        return prev;
      }
      return rect;
    });
  }, []);

  const value = useMemo(
    () => ({
      slotRect,
      isSlotActive,
      mapProps,
      registerSlot,
      updateSlotRect,
      setMapProps,
    }),
    [slotRect, isSlotActive, mapProps, registerSlot, updateSlotRect]
  );

  return (
    <PersistentMapContext.Provider value={value}>
      {children}
    </PersistentMapContext.Provider>
  );
}

export function usePersistentMap() {
  return useContext(PersistentMapContext);
}
