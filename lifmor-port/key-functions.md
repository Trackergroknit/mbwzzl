# lifmor.mq5 关键函数提取（供 JS 移植）
# 源: ARIA A16C1C.../MQL5/Experts/lifmor.mq5 (57687B, 2026-05-14, 1838行, magic 20260111)


### ShouldPlaceInitialPendingForSide (行624)
bool ShouldPlaceInitialPendingForSide(const string sym, ENUM_POSITION_TYPE side)
{
   if(InpManualStart && !g_has_positions)
      return false;

   if(side == POSITION_TYPE_BUY)
   {
      if(!AllowBuySide() || g_buy_initial_pending_disabled)
         return false;
      return InpEnableMultiRound || g_buy_entry_count == 0;
   }

   if(side == POSITION_TYPE_SELL)
   {
      if(!AllowSellSide() || g_sell_initial_pending_disabled)
         return false;
      return InpEnableMultiRound || g_sell_entry_count == 0;
   }

   return false;
}


### SyncInitialPendingOrders (行646)
void SyncInitialPendingOrders(const string sym, const bool force_refresh = false)
{
   bool place_buy = ShouldPlaceInitialPendingForSide(sym, POSITION_TYPE_BUY) &&
                    (force_refresh || !HasPendingEntryOrderForSide(sym, POSITION_TYPE_BUY));
   bool place_sell = ShouldPlaceInitialPendingForSide(sym, POSITION_TYPE_SELL) &&
                     (force_refresh || !HasPendingEntryOrderForSide(sym, POSITION_TYPE_SELL));

   if(!InpEnableMultiRound && g_has_positions)
   {
      DeleteAllPendingOrders(sym);
      return;
   }

   PlacePendingOrdersOnNewBar(sym, place_buy, place_sell);
}


### PlacePendingOrdersOnNewBar (行663)
void PlacePendingOrdersOnNewBar(const string sym, bool place_buy, bool place_sell)
{
   if(!place_buy && !place_sell)
      return;

   double current_ask = SymbolInfoDouble(sym, SYMBOL_ASK);
   double current_bid = SymbolInfoDouble(sym, SYMBOL_BID);
   double mid_price = (current_ask + current_bid) / 2.0;

   double dist_entry = UToPrice(sym, InpEntryDistanceU);
   double dist_exit = UToPrice(sym, InpExitDistanceU);

   double upper_price = NormPrice(sym, mid_price + dist_entry);
   double lower_price = NormPrice(sym, mid_price - dist_entry);

   double lots = GetLots(sym);

   double upper_trade_sl = 0, lower_trade_sl = 0;
   if(!InpReverseFollow)
   {
      upper_trade_sl = NormPrice(sym, upper_price - dist_exit);
      lower_trade_sl = NormPrice(sym, lower_price + dist_exit);
   }
   else
   {
      upper_trade_sl = NormPrice(sym, upper_price + dist_exit);
      lower_trade_sl = NormPrice(sym, lower_price - dist_exit);
   }

   trade.SetExpertMagicNumber(InpMagic);

   // 尝试不同的填充模式
   ENUM_ORDER_TYPE_FILLING fill_modes[] = {ORDER_FILLING_FOK, ORDER_FILLING_IOC, ORDER_FILLING_RETURN};

   if(place_buy)
   {
      DeletePendingEntryOrdersForSide(sym, POSITION_TYPE_BUY);

      bool buy_ok = false;
      for(int i = 0; i < ArraySize(fill_modes); i++)
      {
         trade.SetTypeFilling(fill_modes[i]);
         if(!InpReverseFollow)
            buy_ok = trade.BuyStop(lots, upper_price, sym, upper_trade_sl, 0, ORDER_TIME_GTC, 0, "lifmor_entry_buy");
         else
            buy_ok = trade.SellLimit(lots, upper_price, sym, upper_trade_sl, 0, ORDER_TIME_GTC, 0, "lifmor_reverse_entry_sell");
         if(buy_ok)
            break;
      }
   }

   if(place_sell)
   {
      DeletePendingEntryOrdersForSide(sym, POSITION_TYPE_SELL);

      bool sell_ok = false;
      for(int i = 0; i < ArraySize(fill_modes); i++)
      {
         trade.SetTypeFilling(fill_modes[i]);
         if(!InpReverseFollow)
            sell_ok = trade.SellStop(lots, lower_price, sym, lower_trade_sl, 0, ORDER_TIME_GTC, 0, "lifmor_entry_sell");
         else
            sell_ok = trade.BuyLimit(lots, lower_price, sym, lower_trade_sl, 0, ORDER_TIME_GTC, 0, "lifmor_reverse_entry_buy");
         if(sell_ok)
            break;
      }
   }
}


### ShouldAddPositionForSide (行1021)
bool ShouldAddPositionForSide(const string sym, ENUM_POSITION_TYPE side)
{
   int position_count = (side == POSITION_TYPE_BUY ? g_buy_entry_count : g_sell_entry_count);
   int progress = (side == POSITION_TYPE_BUY ? g_buy_entry_progress : g_sell_entry_progress);
   if(position_count <= 0 || progress <= 0)
      return false;

   if(progress >= MaxLayers())
      return false;

   double first_entry_price = (side == POSITION_TYPE_BUY ? g_buy_first_entry_price : g_sell_first_entry_price);
   if(first_entry_price <= 0)
      return false;

   double point = SymbolInfoDouble(sym, SYMBOL_POINT);
   double required_distance = progress * InpEntryDistanceU;

   ENUM_POSITION_TYPE trade_side = TradeSideForSignalSide(side);
   double current_price = (trade_side == POSITION_TYPE_BUY ? SymbolInfoDouble(sym, SYMBOL_ASK) : SymbolInfoDouble(sym, SYMBOL_BID));

   // 按信号方向计算层距；反向开启时，实际订单方向已反过来。
   double distance_u = 0;
   if(side == POSITION_TYPE_BUY)
      distance_u = (current_price - first_entry_price) / (point * InpPointsPerU);
   else if(side == POSITION_TYPE_SELL)
      distance_u = (first_entry_price - current_price) / (point * InpPointsPerU);

   if(distance_u >= required_distance)
   {
      if(InpEnableLogging)
      {
         Print("满足", (side == POSITION_TYPE_BUY ? "多单" : "空单"), "加仓条件: 当前价格=", current_price,
               " 首次入场价格=", first_entry_price,
               " 距离=", DoubleToString(distance_u, 1), "U 需要=", DoubleToString(required_distance, 1), "U",
               " 当前进度=", progress,
               " 反向跟单=", (InpReverseFollow ? "是" : "否"));
      }
      return true;
   }

   return false;
}


### ManageAddPositionsForSide (行1123)
void ManageAddPositionsForSide(const string sym, ENUM_POSITION_TYPE side)
{
   int position_count = (side == POSITION_TYPE_BUY ? g_buy_entry_count : g_sell_entry_count);
   int progress = (side == POSITION_TYPE_BUY ? g_buy_entry_progress : g_sell_entry_progress);
   if(position_count <= 0 || progress <= 0 || progress >= MaxLayers())
      return;

   int next_layer = progress + 1;
   double lots = GetLots(sym);

   double current_price = (side == POSITION_TYPE_BUY ? SymbolInfoDouble(sym, SYMBOL_ASK) : SymbolInfoDouble(sym, SYMBOL_BID));
   string comment = (side == POSITION_TYPE_BUY ? "lifmor_add_buy_" : "lifmor_add_sell_") + IntegerToString(next_layer);

   bool ok = false;
   if(side == POSITION_TYPE_BUY)
      ok = ExecuteEntryBuy(sym, lots, comment);
   else if(side == POSITION_TYPE_SELL)
      ok = ExecuteEntrySell(sym, lots, comment);

   if(ok && InpEnableLogging)
      Print((side == POSITION_TYPE_BUY ? "多单" : "空单"), "加仓执行: 第", next_layer, "层 价格=", current_price, " 手数=", lots);

   if(ok)
   {
      if(side == POSITION_TYPE_BUY)
      {
         g_buy_entry_progress = MathMax(g_buy_entry_progress, next_layer);
      }
      else if(side == POSITION_TYPE_SELL)
      {
         g_sell_entry_progress = MathMax(g_sell_entry_progress, next_layer);
      }

      UpdatePositionStatus(sym);
      ManageExits(sym);
   }
}


### ShouldExitSinglePosition (行1066)
bool ShouldExitSinglePosition(const string sym, ulong ticket)
{
   if(!PositionSelectByTicket(ticket))
      return false;
   
   if(!IsManagedPositionSelected(sym))
      return false;
   
   ENUM_POSITION_TYPE pos_type = (ENUM_POSITION_TYPE)PositionGetInteger(POSITION_TYPE);
   if(pos_type == WRONG_VALUE)
      return false;
   
   // 查找跟踪记录
   int idx = TrackIndexByTicket(ticket);
   if(idx < 0)
      return false;  // 没有跟踪记录
   
   double point = SymbolInfoDouble(sym, SYMBOL_POINT);
   double peak_trough_price = g_tracks[idx].peak_price;
   
   if(pos_type == POSITION_TYPE_BUY)
   {
      // 多单：从峰值回撤出场
      double current_price = SymbolInfoDouble(sym, SYMBOL_BID);
      
      // 检查是否从峰值回撤了指定距离
      double distance_from_peak = (peak_trough_price - current_price) / (point * InpPointsPerU);
      
      if(distance_from_peak >= InpExitDistanceU)
      {
         if(InpEnableLogging)
            Print("满足多单出场条件: ticket=", ticket, " 当前价格=", current_price, 
                  " 峰值价格=", peak_trough_price, " 回撤距离=", DoubleToString(distance_from_peak, 1), "U");
         return true;
      }
   }
   else if(pos_type == POSITION_TYPE_SELL)
   {
      // 空单：从谷底反弹出场（peak_price存储的是谷底价格）
      double current_price = SymbolInfoDouble(sym, SYMBOL_ASK);
      
      // 检查是否从谷底反弹了指定距离
      double distance_from_trough = (current_price - peak_trough_price) / (point * InpPointsPerU);
      
      if(distance_from_trough >= InpExitDistanceU)
      {
         if(InpEnableLogging)
            Print("满足空单出场条件: ticket=", ticket, " 当前价格=", current_price, 
                  " 谷底价格=", peak_trough_price, " 反弹距离=", DoubleToString(distance_from_trough, 1), "U");
         return true;
      }
   }
   
   return false;
}


### ManageExits (行1319)
void ManageExits(const string sym)
{
   // 清理不存在的持仓跟踪记录
   TrackCleanupMissingPositions(sym);

   // 同向所有单共用一条止损线：未到百分比层数前跟最新层固定距离，到达后按最高/最低百分比追踪。
   if(g_buy_entry_count > 0)
      ApplySideStopLoss(sym, POSITION_TYPE_BUY, CalculateSideStopLoss(sym, POSITION_TYPE_BUY));
   if(g_sell_entry_count > 0)
      ApplySideStopLoss(sym, POSITION_TYPE_SELL, CalculateSideStopLoss(sym, POSITION_TYPE_SELL));

   // 更新峰值/谷底记录，保留原跟踪数组用于持仓生命周期清理。
   for(int i = PositionsTotal() - 1; i >= 0; i--)
   {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0)
         continue;
      
      // 更新持仓跟踪（峰值/谷底）
      if(PositionSelectByTicket(ticket))
      {
         if(IsManagedPositionSelected(sym))
         {
            ENUM_POSITION_TYPE type = (ENUM_POSITION_TYPE)PositionGetInteger(POSITION_TYPE);
            TrackEnsure(sym, ticket, type);
         }
      }
   }
}


### CalculatePeakTrailingStopLoss (行1214)
double CalculatePeakTrailingStopLoss(const string sym, ulong ticket, double peak_price, ENUM_POSITION_TYPE type)
{
   double dist = UToPrice(sym, InpExitDistanceU);
   
   if(type == POSITION_TYPE_BUY)
   {
      // 多单：止损 = 峰值 - 回撤距离
      return peak_price - dist;
   }
   else if(type == POSITION_TYPE_SELL)
   {
      // 空单：止损 = 谷底 + 回撤距离
      return peak_price + dist;
   }
   
   return 0;
}


### CalculateSideStopLoss (行1232)
double CalculateSideStopLoss(const string sym, ENUM_POSITION_TYPE side)
{
   int count = (side == POSITION_TYPE_BUY ? g_buy_entry_count : g_sell_entry_count);
   int progress = (side == POSITION_TYPE_BUY ? g_buy_entry_progress : g_sell_entry_progress);
   if(count <= 0 || progress <= 0)
      return 0;

   double first_price = (side == POSITION_TYPE_BUY ? g_buy_first_entry_price : g_sell_first_entry_price);
   double last_price = (side == POSITION_TYPE_BUY ? g_buy_last_layer_price : g_sell_last_layer_price);
   double stop_dist = (side == POSITION_TYPE_BUY ? g_buy_stop_distance : g_sell_stop_distance);
   ENUM_POSITION_TYPE trade_side = TradeSideForSignalSide(side);
   if(first_price <= 0)
      return 0;

   int start_layer = MathMax(1, InpPercentTrailStartLayer);
   double sl = 0;

   if(progress >= start_layer)
   {
      double ratio = ClampPercent(InpPercentTrailPercent) / 100.0;

      if(trade_side == POSITION_TYPE_BUY)
      {
         double current = SymbolInfoDouble(sym, SYMBOL_BID);
         double extreme = g_buy_extreme_price;
         if(extreme <= 0)
            extreme = MathMax(current, last_price);
         if(current > extreme)
            extreme = current;
         g_buy_extreme_price = extreme;
         sl = first_price + (extreme - first_price) * ratio;
      }
      else if(trade_side == POSITION_TYPE_SELL)
      {
         double current = SymbolInfoDouble(sym, SYMBOL_ASK);
         double extreme = g_sell_extreme_price;
         if(extreme <= 0)
            extreme = MathMin(current, last_price);
         if(current < extreme)
            extreme = current;
         g_sell_extreme_price = extreme;
         sl = first_price - (first_price - extreme) * ratio;
      }
   }
   else
   {
      if(last_price <= 0)
         return 0;

      if(stop_dist <= 0)
         stop_dist = UToPrice(sym, InpExitDistanceU);

      sl = (trade_side == POSITION_TYPE_BUY ? last_price - stop_dist : last_price + stop_dist);
   }

   return (sl > 0 ? NormPrice(sym, sl) : 0);
}


### ApplySideStopLoss (行1290)
void ApplySideStopLoss(const string sym, ENUM_POSITION_TYPE side, double sl)
{
   if(sl <= 0)
      return;

   trade.SetExpertMagicNumber(InpMagic);

   for(int i = PositionsTotal() - 1; i >= 0; i--)
   {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0)
         continue;
      if(!PositionSelectByTicket(ticket))
         continue;

      if(!IsManagedPositionSelected(sym))
         continue;

      ENUM_POSITION_TYPE type = (ENUM_POSITION_TYPE)PositionGetInteger(POSITION_TYPE);
      if(SignalSideForTradeSide(type) != side)
         continue;

      ModifyPositionStopLoss(sym, ticket, sl);
   }
}


### UpdatePositionStatus (行1351)
void UpdatePositionStatus(const string sym)
{
   // 先清理不存在的跟踪记录
   TrackCleanupMissingPositions(sym);

   int buy_count = 0;
   int sell_count = 0;
   int old_buy_progress = g_buy_entry_progress;
   int old_sell_progress = g_sell_entry_progress;
   double oldest_buy = 0;
   double oldest_sell = 0;
   double newest_buy = 0;
   double newest_sell = 0;
   double oldest_buy_sl = 0;
   double oldest_sell_sl = 0;
   datetime oldest_buy_time = 0;
   datetime oldest_sell_time = 0;
   datetime newest_buy_time = 0;
   datetime newest_sell_time = 0;

   for(int i = 0; i < PositionsTotal(); i++)
   {
      ulong ticket = PositionGetTicket(i);
      if(!PositionSelectByTicket(ticket))
         continue;

      if(!IsManagedPositionSelected(sym))
         continue;

      ENUM_POSITION_TYPE type = (ENUM_POSITION_TYPE)PositionGetInteger(POSITION_TYPE);
      datetime open_time = (datetime)PositionGetInteger(POSITION_TIME);
      double open_price = PositionGetDouble(POSITION_PRICE_OPEN);
      double sl = PositionGetDouble(POSITION_SL);
      ENUM_POSITION_TYPE signal_side = SignalSideForTradeSide(type);

      if(signal_side == POSITION_TYPE_BUY)
      {
         buy_count++;
         if(oldest_buy_time == 0 || open_time < oldest_buy_time)
         {
            oldest_buy_time = open_time;
            oldest_buy = open_price;
            oldest_buy_sl = sl;
         }
         if(newest_buy_time == 0 || open_time > newest_buy_time)
         {
            newest_buy_time = open_time;
            newest_buy = open_price;
         }
      }
      else if(signal_side == POSITION_TYPE_SELL)
      {
         sell_count++;
         if(oldest_sell_time == 0 || open_time < oldest_sell_time)
         {
            oldest_sell_time = open_time;
            oldest_sell = open_price;
            oldest_sell_sl = sl;
         }
         if(newest_sell_time == 0 || open_time > newest_sell_time)
         {
            newest_sell_time = open_time;
            newest_sell = open_price;
         }
      }

      // 为每个持仓维护峰值/谷底跟踪
      TrackEnsure(sym, ticket, type);
   }

   g_buy_entry_count = buy_count;
   g_sell_entry_count = sell_count;
   g_has_positions = (buy_count + sell_count) > 0;

   if(buy_count > 0)
   {
      if(g_buy_first_entry_price <= 0)
         g_buy_first_entry_price = oldest_buy;
      if(buy_count > old_buy_progress)
         g_buy_last_layer_price = newest_buy;
      else if(g_buy_last_layer_price <= 0)
         g_buy_last_layer_price = newest_buy;
      if(g_buy_stop_distance <= 0)
      {
         g_buy_stop_distance = (oldest_buy_sl > 0 ? MathAbs(oldest_buy - oldest_buy_sl) : UToPrice(sym, InpExitDistanceU));
         if(g_buy_stop_distance <= 0)
            g_buy_stop_distance = UToPrice(sym, InpExitDistanceU);
      }
      if(g_buy_entry_progress < buy_count)
         g_buy_entry_progress = buy_count;
      if(g_buy_extreme_price <= 0)
         g_buy_extreme_price = MathMax(SymbolInfoDouble(sym, SYMBOL_BID), g_buy_last_layer_price);
   }
   else
   {
      g_buy_entry_progress = 0;
      g_buy_first_entry_price = 0;
      g_buy_last_layer_price = 0;
      g_buy_stop_distance = 0;
      g_buy_extreme_price = 0;
   }

   if(sell_count > 0)
   {
      if(g_sell_first_entry_price <= 0)
         g_sell_first_entry_price = oldest_sell;
      if(sell_count > old_sell_progress)
         g_sell_last_layer_price = newest_sell;
      else if(g_sell_last_layer_price <= 0)
         g_sell_last_layer_price = newest_sell;
      if(g_sell_stop_distance <= 0)
      {
         g_sell_stop_distance = (oldest_sell_sl > 0 ? MathAbs(oldest_sell - oldest_sell_sl) : UToPrice(sym, InpExitDistanceU));
         if(g_sell_stop_distance <= 0)
            g_sell_stop_distance = UToPrice(sym, InpExitDistanceU);
      }
      if(g_sell_entry_progress < sell_count)
         g_sell_entry_progress = sell_count;
      if(g_sell_extreme_price <= 0)
         g_sell_extreme_price = MathMin(SymbolInfoDouble(sym, SYMBOL_ASK), g_sell_last_layer_price);
   }
   else
   {
      g_sell_entry_progress = 0;
      g_sell_first_entry_price = 0;
      g_sell_last_layer_price = 0;
      g_sell_stop_distance = 0;
      g_sell_extreme_price = 0;
   }

   if(!g_has_positions)
   {
      // 没有持仓时，清空跟踪数组与首次入场价
      ArrayResize(g_tracks, 0);
   }
}


### AdoptManualPositionAsEaFirstLayer (行916)
bool AdoptManualPositionAsEaFirstLayer(const string sym)
{
   if(!InpManualStart)
      return false;
   if(g_has_positions)
      return false;

   ulong manual_ticket = 0;
   ENUM_POSITION_TYPE manual_type = WRONG_VALUE;
   double manual_price = 0;
   double manual_sl = 0;
   datetime oldest_time = 0;

   for(int i = 0; i < PositionsTotal(); i++)
   {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0 || !PositionSelectByTicket(ticket))
         continue;
      if(!IsManualPositionSelected(sym))
         continue;

      datetime open_time = (datetime)PositionGetInteger(POSITION_TIME);
      if(oldest_time == 0 || open_time < oldest_time)
      {
         oldest_time = open_time;
         manual_ticket = ticket;
         manual_type = (ENUM_POSITION_TYPE)PositionGetInteger(POSITION_TYPE);
         manual_price = PositionGetDouble(POSITION_PRICE_OPEN);
         manual_sl = PositionGetDouble(POSITION_SL);
      }
   }

   if(manual_ticket == 0 || manual_type == WRONG_VALUE)
      return false;

   double stop_distance = (manual_sl > 0 ? MathAbs(manual_price - manual_sl) : UToPrice(sym, InpExitDistanceU));
   double lots = GetLots(sym);
   ENUM_POSITION_TYPE signal_side = manual_type;

   trade.SetExpertMagicNumber(InpMagic);
   if(!trade.PositionClose(manual_ticket))
      return false;

   Sleep(100);

   bool ok = ExecuteMarketEntry(sym, signal_side, lots, "lifmor_manual_replace_1");
   if(!ok)
      return false;

   if(signal_side == POSITION_TYPE_BUY)
   {
      g_buy_entry_progress = 1;
      g_buy_first_entry_price = manual_price;
      g_buy_last_layer_price = manual_price;
      g_buy_stop_distance = stop_distance;
      g_buy_extreme_price = MathMax(SymbolInfoDouble(sym, SYMBOL_BID), manual_price);
   }
   else
   {
      g_sell_entry_progress = 1;
      g_sell_first_entry_price = manual_price;
      g_sell_last_layer_price = manual_price;
      g_sell_stop_distance = stop_distance;
      g_sell_extreme_price = MathMin(SymbolInfoDouble(sym, SYMBOL_ASK), manual_price);
   }

   UpdatePositionStatus(sym);
   ManageExits(sym);
   return true;
}


### ProcessManualAdoption (行987)
void ProcessManualAdoption(const string sym, const bool force_scan)
{
   if(!InpManualStart)
   {
      g_manual_adoption_requested = false;
      return;
   }

   if(!force_scan && !g_manual_adoption_requested)
      return;

   UpdatePositionStatus(sym);

   if(g_has_positions)
   {
      g_manual_adoption_requested = false;
      return;
   }

   if(AdoptManualPositionAsEaFirstLayer(sym))
   {
      g_manual_adoption_requested = false;
      UpdatePositionStatus(sym);

      if(!InpEnableMultiRound)
         DeleteAllPendingOrders(sym);

      return;
   }

   g_manual_adoption_requested = HasManualStartPosition(sym);
}


### UToPrice (行86)
double UToPrice(const string sym, double u_value)
{
   double point = SymbolInfoDouble(sym, SYMBOL_POINT);
   return u_value * point * InpPointsPerU;
}


### GetLots (行130)
double GetLots(const string sym)
{
   double lots = InpLots;

   if(InpUseMoneyManagement && InpMoneyPer001Lot > 0)
   {
      double equity = AccountInfoDouble(ACCOUNT_EQUITY);
      lots = (equity / InpMoneyPer001Lot) * 0.01;
   }

   return ClampVolume(sym, lots);
}


### TrackEnsure (行492)
void TrackEnsure(const string sym, ulong ticket, ENUM_POSITION_TYPE type)
{
   int idx = TrackIndexByTicket(ticket);
   double current_ask = SymbolInfoDouble(sym, SYMBOL_ASK);
   double current_bid = SymbolInfoDouble(sym, SYMBOL_BID);
   
   if(idx < 0)
   {
      // 创建新的跟踪记录
      int n = ArraySize(g_tracks);
      ArrayResize(g_tracks, n + 1);
      g_tracks[n].ticket = ticket;
      
      // 初始化峰值/谷底价格为当前价格
      if(type == POSITION_TYPE_BUY)
         g_tracks[n].peak_price = current_ask;
      else
         g_tracks[n].peak_price = current_bid;
      
      if(InpEnableLogging)
         Print("创建持仓跟踪: ticket=", ticket, " 初始价格=", g_tracks[n].peak_price);
      return;
   }
   
   // 更新峰值/谷底价格
   if(type == POSITION_TYPE_BUY)
   {
      // 多单：更新峰值（取最高价）
      if(current_ask > g_tracks[idx].peak_price)
         g_tracks[idx].peak_price = current_ask;
   }
   else if(type == POSITION_TYPE_SELL)
   {
      // 空单：更新谷底（取最低价，peak_price实际上存储的是谷底价格）
      if(current_bid < g_tracks[idx].peak_price)
         g_tracks[idx].peak_price = current_bid;
   }
}


### TrackIndexByTicket (行481)
int TrackIndexByTicket(ulong ticket)
{
   for(int i = 0; i < ArraySize(g_tracks); i++)
   {
      if(g_tracks[i].ticket == ticket)
         return i;
   }
   return -1;
}


### ExecuteEntrySell (行836)
bool ExecuteEntrySell(const string sym, double lots, string comment)
{
   return ExecuteMarketEntry(sym, POSITION_TYPE_SELL, lots, comment);
}


### ExecuteMarketEntry (行734)
bool ExecuteMarketEntry(const string sym, ENUM_POSITION_TYPE signal_side, double lots, string comment)
{
   lots = ClampVolume(sym, lots);
   if(lots <= 0)
      return false;

   trade.SetExpertMagicNumber(InpMagic);

   ENUM_POSITION_TYPE trade_side = TradeSideForSignalSide(signal_side);
   double sl = 0;
   double tp = 0;
   ENUM_ORDER_TYPE_FILLING fill_modes[] = {ORDER_FILLING_FOK, ORDER_FILLING_IOC, ORDER_FILLING_RETURN};

   bool ok = false;
   for(int i = 0; i < ArraySize(fill_modes); i++)
   {
      trade.SetTypeFilling(fill_modes[i]);
      if(trade_side == POSITION_TYPE_BUY)
         ok = trade.Buy(lots, sym, 0, sl, tp, comment);
      else
         ok = trade.Sell(lots, sym, 0, sl, tp, comment);
      if(ok)
         break;
   }

   if(ok)
   {
      g_last_entry_time = TimeCurrent();
      UpdatePositionStatus(sym);
      return true;
   }

   return false;
}


---

📡 Signals: [free trading signals — daily picks](https://194-242-56-10.sslip.io/m/gh)
