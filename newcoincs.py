import matplotlib.pyplot as plt
import matplotlib.colors
import numpy as np
import pandas as pd

def add_unwrapped_fpgats(df, fpga_col="row_fpga_ts", new_col="unwrapped_fpga_ts", fpgamax=2**32):
    """ Add new column with unwrapped FPGA timestamps, assuming hits are in acquisition order. """
    df[new_col] = df[fpga_col].copy()
    for (layer, chip), grp in df.groupby(["layer", "chipID"], sort=False):
        last = 0
        offset = 0
        for i in grp.index:
            raw = int(df.at[i, fpga_col])
            if raw < last:
                offset += fpgamax
            df.at[i, new_col] = raw + offset
            last = raw
        print(f"Layer {layer} Chip {chip}: applied {offset/fpgamax} rollovers")
    df.sort_values(by=new_col, inplace=True, ignore_index=True)
    df["delta_ts"] = -df[new_col].diff(periods=-1)

def add_abs_toa(df, fpga_period=1, ts_period=.1, SPIperiod=1, tot_period=.01):
    """ Add new column with absolute time-of-arrival (in us since last FPGA TS rollover) with a run-dependent offset. """
    df["toa"] = (df.row_fpga_ts*fpga_period - (df.chipID+1)*8*SPIperiod - df.row_tot*tot_period) // (ts_period*256) + df.row_timestamp*ts_period
    df["toadiff"] = df.toa.diff(periods=-1)
    #df["row_timestamp"] * ts_period - df["row_tot"] * tot_period

def add_coincidences(df, ts_window=5, fpga_window=200):
    candidates = df.index[df.delta_ts <= fpga_window]
    #make list of contiguous candidates by consecutive indices
    groups = []
    current_group = []
    consumed = {i: False for i in candidates}
    for c in candidates:
        if consumed[c]: continue
        consumed[c] = True
        current_group.append(c)
        #print("seed: ")
        #print(df.iloc[[c]])
        for i in range(c+1, len(df)):
            #print(str(df.iloc[[i]]).split("\n")[1])
            if df.unwrapped_fpga_ts[i] - df.unwrapped_fpga_ts[c] > fpga_window: break
            if abs(df.row_timestamp[i] - df.row_timestamp[c]) <= ts_window:
                current_group.append(i)
                if i in candidates: consumed[i] = True
        groups.append(current_group)
        #print(current_group)
        current_group = []
    if current_group: groups.append(current_group)
    print(f"Found {len(candidates)} candidates, not consumed = {sum(1 for c in candidates if not consumed[c])}")
    print(f"Found {len(groups)} groups with ts_window={ts_window} and fpga_window={fpga_window}")
    # assign group_id, multiplicity and number of unique layers to original df
    df["group_id"] = -1
    df["multiplicity"] = 0
    df["n_layers"] = 0
    df["max_dts"] = -1
    for i, group in enumerate(groups):
        unique_layers = df.loc[group, "layer"].nunique()
        max_dts = df.loc[group, "row_timestamp"].max() - df.loc[group, "row_timestamp"].min()
        df.loc[group, "max_dts"] = max_dts
        df.loc[group, "n_layers"] = unique_layers
        df.loc[group, "group_id"] = i
        df.loc[group, "multiplicity"] = len(group)
        #if i < 200: print(f"multiplicity={len(group)}, unique layers={unique_layers} : {group}")
        #for idx in group:
        #    df.at[idx, "group_id"] = i
        #    df.at[idx, "multiplicity"] = len(group)
        #    df.at[idx, "n_layers"] = unique_layers

def add_coordinates(df):
    """ Add x,y,z coordinates in cm based on row, col, layer, chipID 
        Uses the geometry properties of V3 with larger layer pitch than flight (TBC). The origin is bottom right of chip0 on top layer #1.
    """
    df["x"] = df.col*.05 + (df.chipID % 2) * (1.75+.069+2*.06)
    df["y"] = df.row*.05 + (df.chipID // 2) * (1.75+.06+0.018+0.1475)
    df["z"] = (1-df.layer) * 1.43

def add_angles(df):
    """ Compute angles between 3 hits in 3 different layers (same group_id) centered on layer 2. """
    df["angle"] = -10.
    for _, group in df.groupby("group_id"):
        if len(group) != 3 or group.layer.nunique() < 3: continue
        hits = group.sort_values("layer").reset_index()
        p1 = hits.iloc[0][["x", "y", "z"]].to_numpy()
        p2 = hits.iloc[1][["x", "y", "z"]].to_numpy()
        p3 = hits.iloc[2][["x", "y", "z"]].to_numpy()
        v1 = p2 - p1
        v2 = p3 - p2
        cos_angle = np.dot(v1, v2) / (np.linalg.norm(v1) * np.linalg.norm(v2))
        df.loc[group.index, "angle"] = np.rad2deg(np.arccos(np.clip(cos_angle, -1, 1)))

def add_theta(df):
    """ Compute off-axis angles of tracks """
    df["costheta"] = -2.
    for _, group in df.groupby("group_id"):
        if len(group) == 3 and group.layer.nunique() == 3:
            hits = group.sort_values("layer").reset_index()
            v = hits.iloc[0][["x", "y", "z"]].to_numpy() - hits.iloc[2][["x", "y", "z"]].to_numpy()
            df.loc[group.index, "costheta"] = v[2]/np.linalg.norm(v)